"""sky_level: the display level of the sky, and sky darker than it should be.

The sky is read from sky blocks: star-masked medians in blocks of about
21 arcsec (`_common.sky_blocks`).

Result ids:

- ``sky_level`` (display level): the robust mode of the darkest substantial
  population of the sky blocks (the darkest histogram peak at least a quarter
  as high as the highest), so a galaxy or nebula that fills most of the frame
  does not lift it (a global median would) and the dark gaps of cirrus do not
  lower it (a darkest-quantile cut would). NOT_MEASURED when no block is free
  of stars.
- ``sky_level:dark_gap`` (ratio): the 5th over the 50th percentile of the
  star- and object-free background on a 4 arcsec/px grid: how dark the gaps
  between cirrus are. NOT_MEASURED on an image sampled coarser than 4 arcsec/px
  or smaller than 64 x 64 cells of that grid.
- ``sky_level:dark_patch`` (sky noise): sky darker than its surroundings. Each
  sky block is compared with the median of the blocks within 5.5 arcmin
  (inside the frame); blocks deeper than one sky noise join into patches, and
  the value is the mean depth of the deepest patch of at least
  PATCH_MIN_ARCMIN2 (0 when there is none). The sky noise is the star finder's
  background rms, expressed per pixel at REFERENCE_SCALE, so neither the
  stretch nor the frame size changes the unit. Cirrus gaps are such patches
  too. The detail gives each patch's level against ``sky_level`` with its
  error (the blocks' scatter about their surroundings over the square root of
  the patch's blocks), as information only: a patch at the sky's level where a
  star's wing should still stand is too dark by that wing.
- ``sky_level:dark_patch@edge`` (sky texture): the same patches where they
  touch the frame's edge or an area without data, their mean depth in units of
  the frame's own sky texture (1.4826 x MAD of the depth of the blocks outside
  every patch); the deepest, 0 when none. On a cirrus sky the texture is large
  and its gaps read about 2; a smooth sky with a hole left at its edge reads
  several times more. Patches in open sky stay with ``dark_patch``: a gap
  between cirrus reads as deep as a hole there.

Both patch measures need MIN_PATCH_BLOCKS sky blocks and a sky noise from the
star finder.
"""

from __future__ import annotations

import warnings
from typing import NamedTuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import ndimage as nd

from ._common import (
    block_mean_f32,
    block_view,
    dilate,
    find_stars,
    gauss_halo,
    near_invalid,
    par_filter,
    sky_blocks,
    worst_points,
)
from .base import REFERENCE_SCALE, DisplayImage, Measure, not_measured, register

MIN_BLOCKS = 16
MIN_GAP_PIXELS = 2000
GAP_GRID_ARCSEC = 4.0  # arcsec per cell of the grid ``dark_gap`` is read on
PATCH_SURROUND_ARCMIN = 5.5  # half-width of the surround (31 blocks of 21 arcsec)
PATCH_DEPTH = 1.0  # sky noises: blocks deeper than this join a patch
PATCH_MIN_ARCMIN2 = 0.9  # smallest patch counted (about 8 blocks)
MIN_PATCH_BLOCKS = 200
PATCH_ID, EDGE_ID = "sky_level:dark_patch", "sky_level:dark_patch@edge"


class _Patch(NamedTuple):
    depth: float  # mean depth below the surroundings, in sky noise
    area: float  # arcmin2
    centre: tuple[float, float]  # (row, column) in blocks
    label: int
    level: float  # mean luminance of the patch's blocks
    level_error: float


# --------------------------------------------------------------------------
# dark_gap
# --------------------------------------------------------------------------


def _dark_gap(image: DisplayImage) -> Measure:
    """``sky_level:dark_gap``: p5 / p50 of the star- and object-free background."""
    mid = "sky_level:dark_gap"
    f = int(round(GAP_GRID_ARCSEC / image.pixel_scale_arcsec))
    if f < 1:
        return not_measured(
            mid,
            f"image sampled at {image.pixel_scale_arcsec:.2f} arcsec/px, "
            "coarser than the 4 arcsec grid",
        )
    y = block_mean_f32(image.luminance, f) if f > 1 else image.luminance
    valid = image.valid_mask if f == 1 else block_view(image.valid_mask, f).all(axis=2)
    if not valid.all():
        fill = np.median(y[valid]) if valid.any() else 0.0
        y = np.where(valid, y, fill).astype(np.float32)
    if min(y.shape) < 64:
        return not_measured(
            mid,
            f"4 arcsec grid only {y.shape[0]} x {y.shape[1]} px",
            samples=int(y.size),
            min_samples=MIN_GAP_PIXELS,
        )
    background = par_filter(nd.median_filter, y, 3, size=7)
    local = par_filter(nd.median_filter, y, 15, size=31)
    star = par_filter(dilate, (y - local) > 0.04, 2, n=2)
    broad = par_filter(nd.median_filter, background, 30, size=61)
    objects = par_filter(dilate, (background - broad) > 0.08, 4, n=4)
    good = ~(star | objects) & valid
    n = int(good.sum())
    if n < MIN_GAP_PIXELS:
        return Measure(mid, None, n, MIN_GAP_PIXELS, "too little star- and object-free background")
    filled = np.where(good, background, np.median(background[good]))
    smooth = par_filter(nd.gaussian_filter, filled, gauss_halo(1.0), sigma=1.0)
    p5, p50 = np.percentile(smooth[good], [5, 50])
    value = float(p5 / p50) if p50 > 0 else float("nan")
    rr, cc = np.nonzero(good & (smooth <= p5))
    worst = worst_points(image, (rr + 0.5) * f - 0.5, (cc + 0.5) * f - 0.5, -smooth[rr, cc])
    detail = f"p5 {p5:.4f} / p50 {p50:.4f} of the background at 4 arcsec/px"
    return Measure(mid, value, n, MIN_GAP_PIXELS, detail, worst, "ratio")


# --------------------------------------------------------------------------
# dark_patch and dark_patch@edge
# --------------------------------------------------------------------------


def _nan_median_window(a: np.ndarray, half: int) -> np.ndarray:
    """Median of the finite values within +-half of each cell (cells outside the grid
    ignored)."""
    padded = np.pad(a.astype(np.float32), half, constant_values=np.nan)
    windows = sliding_window_view(padded, (2 * half + 1, 2 * half + 1))
    out = np.empty(a.shape, np.float32)
    rows = max(1, 4_000_000 // max(1, a.shape[1] * (2 * half + 1) ** 2))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN windows stay NaN
        for r0 in range(0, a.shape[0], rows):
            n = min(rows, a.shape[0] - r0)
            out[r0 : r0 + rows] = np.nanmedian(
                windows[r0 : r0 + rows].reshape(n, a.shape[1], -1), axis=2
            )
    return out


def _patches(
    depth: np.ndarray,
    lum: np.ndarray,
    lab: np.ndarray,
    k: int,
    sky: float,
    block_arcmin2: float,
    sigma: float,
) -> list[_Patch]:
    """The labelled patches of at least PATCH_MIN_ARCMIN2, deepest first."""
    if not k:
        return []
    idx = np.arange(1, k + 1)
    ones = np.ones_like(depth)
    area = nd.sum(ones, lab, idx) * block_arcmin2
    mean = nd.mean(np.nan_to_num(depth), lab, idx)
    centres = nd.center_of_mass(ones, lab, idx)
    level = nd.mean(np.nan_to_num(lum, nan=sky), lab, idx)
    blocks = nd.sum(ones, lab, idx)
    outside = np.isfinite(depth) & (lab == 0)
    scatter = (
        1.4826 * float(np.median(np.abs(depth[outside] - np.median(depth[outside])))) * sigma
        if outside.any()
        else 0.0
    )
    patches = [
        _Patch(float(m), float(ar), c, j, float(lv), scatter / np.sqrt(nb))
        for m, ar, c, j, lv, nb in zip(mean, area, centres, idx, level, blocks, strict=True)
        if ar >= PATCH_MIN_ARCMIN2
    ]
    return sorted(patches, key=lambda p: -p.depth)


def _block_centre(image: DisplayImage, centre: tuple[float, float], b: int) -> tuple[int, int]:
    """The source position of a centre given in blocks of ``b`` px."""
    return image.to_source((centre[0] + 0.5) * b - 0.5, (centre[1] + 0.5) * b - 0.5)


def _against(level: float, error: float, sky: float) -> str:
    """A patch's level against the frame's sky, as information."""
    below = sky - level
    if not below > error:
        return f"at the sky's level ({level:.4f}, {-below:+.4f} +- {error:.4f})"
    return f"{below:.4f} +- {error:.4f} below it"


def _edge_labels(image: DisplayImage, b: int, lab: np.ndarray) -> set[int]:
    """Labels of the patches that touch the frame's edge or come within a margin of an area
    without data (not of a few flagged pixels: `_common.near_invalid`)."""
    h, w = lab.shape
    near = near_invalid(image)
    rim = (
        np.zeros((h, w), bool)
        if near is None
        else near[: h * b, : w * b].reshape(h, b, w, b).any(axis=(1, 3))
    )
    rim[0], rim[-1], rim[:, 0], rim[:, -1] = True, True, True, True
    return set(np.unique(lab[rim & (lab > 0)]).tolist())


def _edge_patches(
    image: DisplayImage,
    b: int,
    depth: np.ndarray,
    lab: np.ndarray,
    patches: list[_Patch],
    sky: float,
) -> Measure:
    """``sky_level:dark_patch@edge`` from the patches, in units of the sky's texture."""
    outside = depth[np.isfinite(depth) & (lab == 0)]
    n = int(outside.size)
    if n < MIN_PATCH_BLOCKS:
        detail = f"only {outside.size} blocks outside the patches to read the sky's texture"
        return Measure(EDGE_ID, None, n, MIN_PATCH_BLOCKS, detail)
    texture = 1.4826 * float(np.median(np.abs(outside - np.median(outside))))
    if not texture > 0:
        return Measure(EDGE_ID, None, n, MIN_PATCH_BLOCKS, "no sky texture to express the depth in")
    at_edge = _edge_labels(image, b, lab)
    edge = [p for p in patches if p.label in at_edge]
    if not edge:
        detail = f"no patch at the frame's edge; sky texture {texture:.3f} sky noise"
        return Measure(EDGE_ID, 0.0, n, MIN_PATCH_BLOCKS, detail, (), "sky texture")
    worst = tuple(_block_centre(image, p.centre, b) for p in edge[:8])
    deepest = edge[0]
    listed = "; ".join(
        f"{w} {p.area:.1f} arcmin2 {p.depth / texture:.2f} "
        f"+- {1.0 / np.sqrt(int((lab == p.label).sum())):.2f}, level {p.level:.4f}"
        for p, w in zip(edge[:8], worst, strict=False)
    )
    detail = (
        f"{len(edge)} patches at the edge; sky texture {texture:.3f} sky noise; against the "
        f"frame's sky {sky:.4f} the deepest is "
        f"{_against(deepest.level, deepest.level_error, sky)}; deepest: {listed}"
    )
    return Measure(
        EDGE_ID, deepest.depth / texture, n, MIN_PATCH_BLOCKS, detail, worst, "sky texture"
    )


def _dark_patch(image: DisplayImage) -> list[Measure]:
    """``sky_level:dark_patch`` and ``sky_level:dark_patch@edge``."""
    sb = sky_blocks(image)
    b = sb.block_px
    lum = sb.lum.astype(np.float32)
    n = int(np.isfinite(lum).sum())
    if n < MIN_PATCH_BLOCKS:
        detail = f"only {n} star-free blocks of {b} px"
        return [Measure(i, None, n, MIN_PATCH_BLOCKS, detail) for i in (PATCH_ID, EDGE_ID)]
    stars = find_stars(image)
    sigma = float(stars.sky_rms) * image.pixel_scale_arcsec / REFERENCE_SCALE
    if stars.error or not np.isfinite(sigma) or sigma <= 0:
        detail = "no sky noise to express the depth in"
        return [Measure(i, None, n, MIN_PATCH_BLOCKS, detail) for i in (PATCH_ID, EDGE_ID)]
    block_arcsec = b * image.pixel_scale_arcsec
    half = max(1, int(round(PATCH_SURROUND_ARCMIN * 60 / block_arcsec)))
    depth = (_nan_median_window(lum, half) - lum) / sigma
    deep = np.nan_to_num(depth, nan=0.0) > PATCH_DEPTH
    lab, k = nd.label(deep, structure=np.ones((3, 3), bool))
    patches = _patches(depth, lum, lab, k, sb.level, (block_arcsec / 60.0) ** 2, sigma)
    edge = _edge_patches(image, b, depth, lab, patches, sb.level)
    if not patches:
        detail = (
            f"no patch of {PATCH_MIN_ARCMIN2:g} arcmin2 deeper than {PATCH_DEPTH:g} sky noise "
            f"({sigma:.4f} display)"
        )
        return [Measure(PATCH_ID, 0.0, n, MIN_PATCH_BLOCKS, detail, (), "sky noise"), edge]
    worst = tuple(_block_centre(image, p.centre, b) for p in patches[:8])
    deepest = patches[0]
    listed = "; ".join(
        f"{w} {p.area:.1f} arcmin2 {p.depth:.2f} = {p.depth * sigma:.4f}, level {p.level:.4f}"
        for p, w in zip(patches[:8], worst, strict=False)
    )
    detail = (
        f"{len(patches)} patches of at least {PATCH_MIN_ARCMIN2:g} arcmin2 deeper than their "
        f"surroundings by {PATCH_DEPTH:g} sky noise ({sigma:.4f} display); against the frame's "
        f"sky {sb.level:.4f} the deepest is "
        f"{_against(deepest.level, deepest.level_error, sb.level)}; deepest: {listed}"
    )
    return [
        Measure(PATCH_ID, deepest.depth, n, MIN_PATCH_BLOCKS, detail, worst, "sky noise"),
        edge,
    ]


# --------------------------------------------------------------------------
# The gate
# --------------------------------------------------------------------------


@register("sky_level", ids=("sky_level", "sky_level:dark_gap", PATCH_ID, EDGE_ID))
def measure(image: DisplayImage) -> list[Measure]:
    """The sky's level, the darkness of its gaps and its dark patches."""
    sb = sky_blocks(image)
    b = sb.block_px
    population = sb.population
    n = int(population.sum())
    valid = int(np.isfinite(sb.lum).sum())
    if n == 0:
        reason = f"no star-free block of {b} px ({valid} valid blocks)"
        out = [not_measured("sky_level", reason, min_samples=MIN_BLOCKS)]
    else:
        jj, ii = np.nonzero(population)
        deviation = np.abs(sb.lum[jj, ii] - sb.level)
        worst = worst_points(image, (jj + 0.5) * b - 0.5, (ii + 0.5) * b - 0.5, deviation)
        lum_all = sb.lum[np.isfinite(sb.lum)]
        detail = (
            f"mode of the darkest population ({n} of {valid} star-masked {b} px blocks); "
            f"median of all blocks {float(np.median(lum_all)):.4f}"
        )
        out = [Measure("sky_level", sb.level, n, MIN_BLOCKS, detail, worst, "display")]
    out.append(_dark_gap(image))
    out.extend(_dark_patch(image))
    return out
