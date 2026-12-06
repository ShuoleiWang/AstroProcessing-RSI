"""black_clip: crushed shadows.

A pixel is at the floor in a channel when its value there is at most 1/65535
plus a quarter step for float rounding (FLOOR): a render that lifts every
pixel below its shadow point to 1/65535 has crushed them as surely as one that
leaves them at 0. Only pixels with data (``DisplayImage.valid``) are counted.

Result ids:

- ``black_clip`` (fraction): the share of the pixels with data that sit at the
  floor in a channel inside an 8-connected group of at least MIN_GROUP floor
  pixels of that channel: a region that lost its shadow gradation. Groups are
  taken per channel, not on their union. The worst places are the blocks of
  64 px (at REFERENCE_SCALE) that hold the most such pixels.
- ``black_clip:isolated`` (pixels): the floor pixels outside such groups
  (single-channel outliers, a few hot or cold pixels), with the number of
  their groups and the largest in the detail. Reported, not a crushed shadow.
- ``black_clip:p0.1`` (display level): the luminance below which the darkest
  0.1 % of the pixels with data lie; NOT_MEASURED when no pixel holds data.

Without a valid mask, a region at exactly 0 in every channel that touches the
frame's edge is named in the detail as a possible no-data border; it is still
counted, because without a mask the gate cannot know.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as nd

from ._common import FLOOR, block_view, pixel_test, worst_points
from .base import DisplayImage, Measure, register

MIN_PIXELS = 10_000
MIN_PIXELS_P01 = 100_000  # 100 pixels in the darkest 0.1 %
# px at REFERENCE_SCALE: an area smaller than a star image (about 5 x 5 px) cannot be a
# shadow region; a block-averaged image counts the same area of sky
MIN_GROUP = 25
EIGHT = np.ones((3, 3), bool)
MAX_DARK_SAMPLES = 20_000  # darkest pixels sampled for the worst places of ``black_clip:p0.1``


def min_group(image: DisplayImage) -> int:
    """MIN_GROUP in this image's pixels (at least 1)."""
    return max(1, math.ceil(MIN_GROUP * image.px(1.0) ** 2 - 1e-9))


def _floor_groups(a: np.ndarray, valid: np.ndarray, group: int) -> tuple[np.ndarray, np.ndarray]:
    """Floor pixels with data in any channel, and those in a channel's 8-connected group of
    at least ``group`` floor pixels of that channel."""
    floor = np.zeros(a.shape[:2], bool)
    area = np.zeros(a.shape[:2], bool)
    for k in range(a.shape[2]):
        m = pixel_test(a, lambda s, k=k: s[..., k] <= FLOOR) & valid
        if not m.any():
            continue
        floor |= m
        lab, n = nd.label(m, structure=EIGHT)
        rr, cc = np.nonzero(m)
        ids = lab[rr, cc]
        del lab
        big = np.bincount(ids, minlength=n + 1)[ids] >= group
        area[rr[big], cc[big]] = True
    return floor, area


def _groups(m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Size, centre row and centre column of the 8-connected groups of a sparse mask."""
    lab, n = nd.label(m, structure=EIGHT)
    rr, cc = np.nonzero(m)
    ids = lab[rr, cc]
    del lab
    size = np.bincount(ids, minlength=n + 1)[1:]
    sum_y = np.bincount(ids, weights=rr, minlength=n + 1)[1:]
    sum_x = np.bincount(ids, weights=cc, minlength=n + 1)[1:]
    return size, sum_y / np.maximum(size, 1), sum_x / np.maximum(size, 1)


def _edge_zero_regions(a: np.ndarray) -> tuple[int, int]:
    """(pixels, regions) at exactly 0 in every channel, connected to the frame's edge."""
    zero = pixel_test(a, lambda s: (s == 0.0).all(axis=2))
    if not zero.any():
        return 0, 0
    lab, _ = nd.label(zero)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    edge = edge[edge > 0]
    if edge.size == 0:
        return 0, 0
    return int(np.isin(lab, edge).sum()), int(edge.size)


def _clipped_worst(image: DisplayImage, clipped: np.ndarray) -> tuple[tuple[int, int], ...]:
    """The 64 px blocks (at REFERENCE_SCALE) holding the most clipped pixels; the pixels
    themselves on an image smaller than one block."""
    if not clipped.any():
        return ()
    b = max(4, int(round(image.px(64))))
    if min(clipped.shape) >= b:
        counts = block_view(clipped, b).sum(axis=2)
        jj, ii = np.nonzero(counts)
        return worst_points(image, (jj + 0.5) * b - 0.5, (ii + 0.5) * b - 0.5, counts[jj, ii])
    rr, cc = np.nonzero(clipped)
    return worst_points(image, rr, cc, np.ones(len(rr)))


def _isolated(image: DisplayImage, iso_mask: np.ndarray, n: int, group: int) -> Measure:
    """``black_clip:isolated`` from the floor pixels outside large groups."""
    iso = int(iso_mask.sum())
    size, gy, gx = _groups(iso_mask) if iso else (np.zeros(0), np.zeros(0), np.zeros(0))
    detail = (
        f"{iso} pixels with data at the floor outside groups of {group} px: "
        f"{len(size)} groups, the largest {int(size.max(initial=0))} px"
    )
    worst = worst_points(image, gy, gx, size.astype(float), 12)
    return Measure("black_clip:isolated", iso, n, MIN_PIXELS, detail, worst, "pixels")


def _darkest(image: DisplayImage, valid: np.ndarray, n: int) -> Measure:
    """``black_clip:p0.1``: the 0.1 percentile of the luminance of the pixels with data."""
    y = image.luminance[valid] if image.valid is not None else image.luminance
    if y.size == 0:
        return Measure("black_clip:p0.1", None, 0, MIN_PIXELS_P01, "no pixel with data")
    p = float(np.percentile(y, 0.1))
    rr, cc = np.nonzero((image.luminance <= p) & valid)
    if len(rr) > MAX_DARK_SAMPLES:
        k = np.linspace(0, len(rr) - 1, MAX_DARK_SAMPLES).astype(int)
        rr, cc = rr[k], cc[k]
    worst = worst_points(image, rr, cc, -image.luminance[rr, cc])
    detail = "luminance of the darkest 0.1 % of pixels with data"
    return Measure("black_clip:p0.1", p, n, MIN_PIXELS_P01, detail, worst, "display")


@register("black_clip", ids=("black_clip", "black_clip:isolated", "black_clip:p0.1"))
def measure(image: DisplayImage) -> list[Measure]:
    """Crushed shadow areas, isolated floor pixels and the darkest 0.1 % level."""
    a = image.rgb
    valid = image.valid_mask
    n = int(valid.sum())
    group = min_group(image)
    floor, clipped = _floor_groups(a, valid, group)
    nz = int(clipped.sum())
    worst = _clipped_worst(image, clipped)
    iso_mask = floor & ~clipped
    isolated = _isolated(image, iso_mask, n, group)
    iso = int(iso_mask.sum())
    del iso_mask
    detail = (
        f"{nz} of {n} pixels with data have a channel at or below 1/65535 in a group of "
        f"{group} px or more ({iso} more outside such groups)"
    )
    if image.valid is None:
        border_px, border_regions = _edge_zero_regions(a)
        if border_px:
            detail += (
                f"; possible no-data border: {border_px} pixels at 0 in every channel in "
                f"{border_regions} regions touching the edge (counted: no valid mask given)"
            )
    clip = Measure("black_clip", nz / max(n, 1), n, MIN_PIXELS, detail, worst, "fraction")
    return [clip, isolated, _darkest(image, valid, n)]
