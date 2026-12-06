"""Helpers shared by the gates of this package (private).

Full-frame work runs in row strips on a few threads (scipy and numpy release the
GIL): a filter is applied to each strip with a halo of real rows at least its
reach, so every output value is computed from the same inputs in the same order
as on the whole frame (bit-identical), and temporaries stay strip-sized.

Products several gates use (the star list, the sky mask, the sky blocks) are
computed once per image object and cached.
"""

from __future__ import annotations

import math
import os
import threading
import weakref
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
import sep
from scipy import ndimage as nd

from .base import DisplayImage

# --------------------------------------------------------------------------
# Per-image cache
# --------------------------------------------------------------------------

_CACHE: weakref.WeakKeyDictionary[DisplayImage, dict] = weakref.WeakKeyDictionary()


def cache(image: DisplayImage) -> dict:
    """The cache of products computed for ``image``; it lives as long as the image."""
    entries = _CACHE.get(image)
    if entries is None:
        entries = {}
        _CACHE[image] = entries
    return entries


# --------------------------------------------------------------------------
# Strip-parallel work
# --------------------------------------------------------------------------

THREADS = max(1, min(8, os.cpu_count() or 1))
STRIP_ROWS = 512  # rows per strip of full-frame work (before the halo)


def strips(h: int, step: int = 1, rows: int = STRIP_ROWS) -> list[tuple[int, int]]:
    """Row ranges covering 0..h, each a multiple of ``step`` rows (the last takes the rest)."""
    n = max(step, rows // step * step)
    cuts = list(range(0, h, n)) + [h]
    out = [(a, b) for a, b in zip(cuts[:-1], cuts[1:], strict=True)]
    if len(out) > 1 and out[-1][1] - out[-1][0] < step:
        out[-2:] = [(out[-2][0], h)]
    return out


_WORKER = threading.local()


def run_strips(fn: Callable[[int, int], object], ranges: list[tuple[int, int]]) -> list:
    """fn(row0, row1) for every range, on THREADS threads, results in order (serially
    when called from one of those threads, so nested strip work keeps THREADS strips
    in memory, not THREADS squared)."""
    if THREADS == 1 or len(ranges) == 1 or getattr(_WORKER, "busy", False):
        return [fn(a, b) for a, b in ranges]

    def call(r: tuple[int, int]) -> object:
        _WORKER.busy = True
        try:
            return fn(*r)
        finally:
            _WORKER.busy = False

    with ThreadPoolExecutor(THREADS) as ex:
        return list(ex.map(call, ranges))


def par_filter(
    fn: Callable[..., np.ndarray], a: np.ndarray, halo: int, dtype=None, **kw
) -> np.ndarray:
    """``fn(a, **kw)`` computed in row strips with ``halo`` rows of real neighbours on
    each side; identical to the whole-frame call for any filter whose output at a
    row depends only on rows within ``halo`` (the boundary mode then applies only
    at the frame's own top and bottom)."""
    h = a.shape[0]
    rows = min(STRIP_ROWS, max(64, -(-h // (2 * THREADS))))
    if h < 2 * rows or THREADS == 1:
        return fn(a, **kw)
    out = np.empty(a.shape, dtype or a.dtype)

    def one(r0: int, r1: int) -> None:
        s0, s1 = max(0, r0 - halo), min(h, r1 + halo)
        out[r0:r1] = fn(a[s0:s1], **kw)[r0 - s0 : r1 - s0]

    run_strips(one, strips(h, 1, max(rows, 2 * halo)))
    return out


def pixel_test(a: np.ndarray, fn: Callable[[np.ndarray], np.ndarray]) -> np.ndarray:
    """A per-pixel boolean ``fn(rows of a)`` over the whole frame, computed in strips."""
    out = np.empty(a.shape[:2], bool)

    def one(r0: int, r1: int) -> None:
        out[r0:r1] = fn(a[r0:r1])

    run_strips(one, strips(a.shape[0]))
    return out


def gauss_halo(sigma: float, truncate: float = 4.0) -> int:
    """Reach in rows of `scipy.ndimage.gaussian_filter` (its kernel radius)."""
    return int(truncate * float(sigma) + 0.5)


# --------------------------------------------------------------------------
# Masks, labels and blocks
# --------------------------------------------------------------------------


def dilate(mask: np.ndarray, n: int) -> np.ndarray:
    """``scipy.ndimage.binary_dilation(mask, iterations=n)`` (cross-shaped element): True
    within city-block distance n of a True pixel, in two passes instead of n."""
    if not mask.any():
        return np.zeros(mask.shape, bool)
    return nd.distance_transform_cdt(~mask, metric="taxicab") <= n


def label_stats(lab: np.ndarray, k: int) -> tuple[np.ndarray, list[tuple[float, float]], list]:
    """Area, centre of mass and bounding slices of labels 1..k of a binary image's labelling:
    equal to ``nd.sum(m, lab, idx)``, ``nd.center_of_mass(m, lab, idx)`` (each label's
    pixels summed one by one in raster order, as their bincount does) and
    ``nd.find_objects(lab)``, without their whole-frame float64 copies."""
    slices = nd.find_objects(lab, k)
    area = np.zeros(k)
    centres: list[tuple[float, float]] = []
    for j, s in enumerate(slices):
        rr, cc = np.nonzero(lab[s] == j + 1)
        zero = np.zeros(rr.size, np.intp)
        area[j] = rr.size
        sum_y = np.bincount(zero, weights=(rr + s[0].start).astype(float), minlength=1)[0]
        sum_x = np.bincount(zero, weights=(cc + s[1].start).astype(float), minlength=1)[0]
        centres.append((sum_y / area[j], sum_x / area[j]))
    return area, centres, slices


def block_view(a: np.ndarray, b: int) -> np.ndarray:
    """(H, W) -> (H // b, W // b, b * b) without copying more than the crop."""
    h, w = a.shape[0] // b * b, a.shape[1] // b * b
    return (
        a[:h, :w].reshape(h // b, b, w // b, b).transpose(0, 2, 1, 3).reshape(h // b, w // b, b * b)
    )


def masked_block_median(
    a: np.ndarray, keep: np.ndarray, b: int, min_share: float = 0.5
) -> np.ndarray:
    """Median per b x b block over the pixels where ``keep``; NaN where fewer than
    ``min_share`` of the block's pixels are kept."""
    nby, nbx = a.shape[0] // b, a.shape[1] // b

    def one(r0: int, r1: int) -> np.ndarray:
        v = block_view(np.where(keep[r0:r1], a[r0:r1], np.nan).astype(np.float32), b)
        v = np.sort(v, axis=2)  # NaN sorts last
        n = np.count_nonzero(np.isfinite(v), axis=2)
        lo = np.take_along_axis(v, np.maximum((n - 1) // 2, 0)[..., None], axis=2)[..., 0]
        hi = np.take_along_axis(v, np.maximum(n // 2, 0)[..., None], axis=2)[..., 0]
        med = 0.5 * (lo + hi)
        med[n < max(1, int(min_share * b * b))] = np.nan
        return med

    if nby == 0:
        return one(0, a.shape[0])
    parts = run_strips(one, strips(nby * b, b))
    return np.concatenate(parts, axis=0) if parts else np.empty((0, nbx), np.float32)


def block_mean_f32(y: np.ndarray, f: int) -> np.ndarray:
    """Mean of f x f blocks (float64 sums, float32 result), in strips."""
    nby = y.shape[0] // f
    if nby == 0:
        return block_view(y, f).mean(axis=2, dtype=np.float64).astype(np.float32)
    parts = run_strips(
        lambda r0, r1: block_view(y[r0:r1], f).mean(axis=2, dtype=np.float64).astype(np.float32),
        strips(nby * f, f),
    )
    return np.concatenate(parts, axis=0)


def worst_points(
    image: DisplayImage, rows: np.ndarray, cols: np.ndarray, score: np.ndarray, n: int = 8
) -> tuple[tuple[int, int], ...]:
    """Source positions of the ``n`` highest scores (NaN last), highest first."""
    if len(score) == 0:
        return ()
    order = np.argsort(-np.nan_to_num(np.asarray(score, float), nan=-np.inf))[:n]
    return tuple(image.to_source(float(rows[i]), float(cols[i])) for i in order)


# --------------------------------------------------------------------------
# The floor, and areas without data
# --------------------------------------------------------------------------

# A sample at or below this is at the bottom of the display range: the 16-bit floor (1/65535)
# plus a quarter step for float rounding.
FLOOR = 1.25 / 65535.0

INVALID_MARGIN = 30  # px at REFERENCE_SCALE: no star is taken this close to an area without data
INVALID_AREA = 20  # px at REFERENCE_SCALE: side of the smallest area without data that counts


def near_invalid(image: DisplayImage) -> np.ndarray | None:
    """True within INVALID_MARGIN of an area without data (a connected no-data region that
    holds a square of INVALID_AREA px: an edge or gap, not a few flagged pixels or a thin
    line, which stay out of every statistic but get no margin); None when there is none."""
    if image.valid is None or image.valid.all():
        return None
    entries = cache(image)
    if "near_invalid" not in entries:
        nodata = ~image.valid
        side = max(1, int(round(image.px(INVALID_AREA))))
        square = par_filter(nd.minimum_filter, nodata.view(np.uint8), side // 2 + 1, size=side) > 0
        lab, k = nd.label(nodata, structure=np.ones((3, 3), bool))
        big = np.zeros(k + 1, bool)
        big[np.unique(lab[square])] = True
        big[0] = False
        del square
        area = big[lab]
        del lab
        margin = max(1, int(round(image.px(INVALID_MARGIN))))
        entries["near_invalid"] = dilate(area, margin) if area.any() else None
    return entries["near_invalid"]


def filled_luminance(image: DisplayImage) -> np.ndarray:
    """The luminance with pixels without data set to the median of the valid ones
    (for filters that cannot skip pixels; nothing is measured on the filled ones)."""
    if image.valid is None or image.valid.all():
        return image.luminance
    entries = cache(image)
    if "filled_lum" not in entries:
        y = image.luminance
        fill = float(np.median(y[image.valid])) if image.valid.any() else 0.0
        entries["filled_lum"] = np.where(image.valid, y, fill).astype(np.float32)
    return entries["filled_lum"]


# --------------------------------------------------------------------------
# Local background and the sky mask
# --------------------------------------------------------------------------

NOISE_BLOCK = 64  # px: the sky mask's noise is measured per block of this side


def _local_bg_small(image: DisplayImage) -> np.ndarray:
    """The local background on the 4x subsampled grid (cached)."""
    entries = cache(image)
    if "local_bg_small" not in entries:
        y = filled_luminance(image)
        entries["local_bg_small"] = par_filter(
            nd.median_filter, np.ascontiguousarray(y[::4, ::4]), 7, size=15, mode="nearest"
        )
    return entries["local_bg_small"]


def local_background_rows(image: DisplayImage, r0: int, r1: int) -> np.ndarray:
    """Rows r0..r1 of `local_background`, without building the whole frame."""
    small = _local_bg_small(image)
    w = image.shape[1]
    return small[np.arange(r0, r1) // 4][:, np.arange(w) // 4]


def local_background(image: DisplayImage) -> np.ndarray:
    """Median of the luminance over 60 px (15 x 15 on a 4x subsampled grid), each value
    repeated over its 4 x 4 pixels (not cached: `local_background_rows` gives strips)."""
    return local_background_rows(image, 0, image.shape[0])


def _noise_rows(image: DisplayImage, y: np.ndarray) -> Callable[[int, int], np.ndarray]:
    """A function giving, for rows s0..s1, the noise (1.4826 x MAD about the local background)
    of each pixel's NOISE_BLOCK px block; one value for the whole frame when it is smaller
    than two blocks. Per block, so that a frame whose noise differs by region does not mask
    its noisier part as stars."""
    h, w = y.shape
    b = NOISE_BLOCK
    if min(h, w) < 2 * b:
        noise = float(np.median(np.abs(y - local_background(image)))) * 1.4826
        return lambda s0, s1: np.full((s1 - s0, w), noise)
    per_block = np.concatenate(
        run_strips(
            lambda r0, r1: (
                1.4826
                * np.median(
                    np.abs(block_view(y[r0:r1] - local_background_rows(image, r0, r1), b)),
                    axis=2,
                )
            ),
            strips(h // b * b, b),
        ),
        axis=0,
    )
    rows_i = np.minimum(np.arange(h) // b, per_block.shape[0] - 1)
    cols_i = np.minimum(np.arange(w) // b, per_block.shape[1] - 1)
    return lambda s0, s1: per_block[rows_i[s0:s1]][:, cols_i]


def sky_mask(image: DisplayImage) -> np.ndarray:
    """True on sky pixels with data (cached): pixels more than 4 noises above the local
    background, grown by 6 px, and pixels above 0.5, grown by 25 px (at REFERENCE_SCALE),
    are left out."""
    entries = cache(image)
    if "sky_mask" in entries:
        return entries["sky_mask"]
    y = filled_luminance(image)
    h = y.shape[0]
    grow_star = max(1, int(round(image.px(6))))
    grow_bright = max(1, int(round(image.px(25))))
    noise_rows = _noise_rows(image, y)
    halo = max(grow_star, grow_bright)
    star = np.empty(y.shape, bool)

    def one(r0: int, r1: int) -> None:
        s0, s1 = max(0, r0 - halo), min(h, r1 + halo)
        ys = y[s0:s1]
        residual = ys - local_background_rows(image, s0, s1)
        found = dilate(residual > 4 * np.maximum(noise_rows(s0, s1), 1e-6), grow_star)
        found |= dilate(ys > 0.5, grow_bright)
        star[r0:r1] = found[r0 - s0 : r1 - s0]

    # small strips: THREADS strips with their halos in memory at once
    run_strips(one, strips(h, 1, max(STRIP_ROWS // 2, 2 * halo)))
    mask = ~star & image.valid_mask
    entries["sky_mask"] = mask
    return mask


# --------------------------------------------------------------------------
# Stars
# --------------------------------------------------------------------------

STAR_BORDER = 30  # px: a source this close to the frame's edge is not star-like


@dataclass(frozen=True)
class Stars:
    """Sources found on the display luminance (image pixels)."""

    x: np.ndarray
    y: np.ndarray
    peak: np.ndarray  # above the mesh background
    r50: np.ndarray  # half-light radius, px
    starlike: np.ndarray  # compact, round and not at the border
    sky_rms: float  # the mesh background's global rms
    error: str | None = None  # set when the star finder failed


def _no_stars(sky_rms: float, error: str | None = None) -> Stars:
    """An empty star list."""
    empty = np.zeros(0)
    return Stars(empty, empty, empty, empty, empty.astype(bool), sky_rms, error)


def find_stars(image: DisplayImage) -> Stars:
    """Sources on the display luminance (cached): `sep` with a 64 px mesh background,
    sources above 6 global sigma and at least 5 px; none near an area without data.

    Star-like: ellipticity below 0.25, half-light radius within 0.5-1.6 times the median of
    the sources with a peak between 0.15 and 0.6, and at least STAR_BORDER px from the edge.
    """
    entries = cache(image)
    if "stars" in entries:
        return entries["stars"]
    # sep subtracts the background in place: a writable copy
    y = np.array(filled_luminance(image), dtype=np.float32, copy=True)
    try:
        sep.set_extract_pixstack(max(300000, y.size // 4))
        sep.set_sub_object_limit(4096)
        background = sep.Background(y, bw=64, bh=64)
        background.subfrom(y)  # in place: equal to y - background.back(), without two more frames
        rms = float(background.globalrms)
        found = sep.extract(y, 6 * rms, minarea=5, deblend_cont=0.01)
    except Exception as exc:  # sep refuses some images (object buffer, flat input)
        entries["stars"] = _no_stars(float("nan"), str(exc))
        return entries["stars"]
    if len(found) == 0:
        entries["stars"] = _no_stars(rms)
        return entries["stars"]
    r50, _ = sep.flux_radius(y, found["x"], found["y"], 12 * np.ones(len(found)), 0.5, subpix=5)
    ellipticity = 1 - found["b"] / np.maximum(found["a"], 1e-6)
    mid = (found["peak"] > 0.15) & (found["peak"] < 0.6)
    median_r50 = float(np.nanmedian(r50[mid])) if mid.any() else float(np.nanmedian(r50))
    h, w = y.shape
    starlike = (
        (ellipticity < 0.25)
        & (r50 < 1.6 * median_r50)
        & (r50 > 0.5 * median_r50)
        & (found["x"] > STAR_BORDER)
        & (found["y"] > STAR_BORDER)
        & (found["x"] < w - STAR_BORDER)
        & (found["y"] < h - STAR_BORDER)
    )
    keep = np.ones(len(found), bool)
    bad = near_invalid(image)
    if bad is not None:  # no source near or in an area without data
        keep = ~bad[
            np.clip(np.round(found["y"]).astype(int), 0, h - 1),
            np.clip(np.round(found["x"]).astype(int), 0, w - 1),
        ]
    stars = Stars(
        np.asarray(found["x"], float)[keep],
        np.asarray(found["y"], float)[keep],
        np.asarray(found["peak"], float)[keep],
        np.asarray(r50, float)[keep],
        starlike[keep],
        rms,
    )
    entries["stars"] = stars
    return stars


# --------------------------------------------------------------------------
# Sky blocks
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SkyBlocks:
    """Star-masked medians in blocks of about 21 arcsec, and the darkest
    substantial population of them (the sky, not a frame-filling object)."""

    block_px: int  # block side, image px
    lum: np.ndarray  # (nby, nbx); NaN where the block is mostly stars
    rgb: np.ndarray  # (nby, nbx, 3)
    population: np.ndarray  # bool (nby, nbx): the darkest population
    level: float  # robust mode of the population's luminance


def darkest_population(values: np.ndarray, step: float = 0.0) -> tuple[np.ndarray, float]:
    """The darkest substantial population of block levels and its level.

    The histogram of all valid values is smoothed; of its peaks at least a quarter
    as high as the highest, the darkest is the sky (a frame-filling galaxy or
    nebula makes brighter peaks or a tail, cirrus gaps only a skirt). The
    population is the values from 3 sigma below the mode to 1 sigma above it,
    sigma from the dark side of the peak; the level is the mean of the values
    within 1 sigma of the mode. ``step``: the spacing of the values the source
    samples can take (``DisplayImage.quantum``); no bin is narrower, and the
    mean, unlike a median, falls between the steps.
    """
    v = np.asarray(values, float)
    ok = np.isfinite(v)
    if ok.sum() == 0:
        return np.zeros(v.shape, bool), float("nan")
    x = v[ok]
    lo, p25, hi = np.percentile(x, [0.5, 25, 99.5])
    # bin width from the dark end, not from the object's spread
    width = max((p25 - lo) / 10.0, 2.0 / 65535.0, step)
    nb = int(min(4096, max(1, math.ceil((hi - lo) / width))))
    hist, edges = np.histogram(x, bins=nb, range=(lo, lo + nb * width))
    smooth = nd.gaussian_filter1d(hist.astype(float), 2.0, mode="constant")
    peaks = [
        i
        for i in range(nb)
        if smooth[i] >= 0.25 * smooth.max()
        and (i == 0 or smooth[i] >= smooth[i - 1])
        and (i == nb - 1 or smooth[i] > smooth[i + 1])
    ]
    k = peaks[0] if peaks else int(np.argmax(smooth))
    mode = 0.5 * (edges[k] + edges[k + 1])
    below = x[x <= mode]
    sig = float(1.4826 * np.median(mode - below)) if below.size else width
    sig = max(sig, width)
    population = ok & (v >= mode - 3 * sig) & (v <= mode + sig)
    near = x[np.abs(x - mode) <= sig]
    return population, float(np.mean(near)) if near.size else float(mode)


def sky_blocks(image: DisplayImage) -> SkyBlocks:
    """Star-masked medians of luminance and of each channel in blocks of 32 px at
    REFERENCE_SCALE (about 21 arcsec), and their darkest population (cached)."""
    entries = cache(image)
    if "sky_blocks" in entries:
        return entries["sky_blocks"]
    b = max(4, int(round(image.px(32))))
    keep = sky_mask(image)
    lum = masked_block_median(image.luminance, keep, b)
    # strided channel views, copied per strip
    rgb = np.stack([masked_block_median(image.rgb[..., k], keep, b) for k in range(3)], axis=-1)
    population, level = darkest_population(lum, image.quantum)
    blocks = SkyBlocks(b, lum, rgb, population, level)
    entries["sky_blocks"] = blocks
    return blocks
