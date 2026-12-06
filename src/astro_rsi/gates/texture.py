"""texture: a smooth patch pasted into a noisy picture.

The pixel noise of a picture is part of it: an area smoothed far more than its
surroundings, with a sharp boundary, reads as pasted in.

``texture:flat_patch`` (source pixels): the area of the largest pasted patch,
0 when there is none. The local noise is the luminance minus its 3 x 3 median,
as an rms over NOISE_WINDOW px windows of the sky mask (compact sources and
bright light left out); the sky's noise is its median. Areas whose noise is
below FLAT_FRACTION of the sky's are candidates; one is a pasted patch when
the noise BAND px outside its boundary is at least STEP times the noise BAND
px inside it. A region denoised more on purpose, such as the subject, fades
over hundreds of pixels: its noise stays above FLAT_FRACTION and changes
little across any few pixels. NOT_MEASURED with fewer than MIN_SKY sky pixels.
The worst places are the centres of the largest patches.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from scipy import ndimage as nd

from ._common import filled_luminance, par_filter, sky_mask
from .base import DisplayImage, Measure, register

NOISE_WINDOW = 9  # px
FLAT_FRACTION = 0.05  # of the sky's median pixel noise
BAND = (5, 12)  # px from the boundary, inside and outside
STEP = 5.0  # outside noise over inside noise
MIN_REGION = 20  # px: smaller areas have no band to measure
MIN_SKY = 10_000  # sky pixels needed for the noise scale
EIGHT = np.ones((3, 3), bool)


def noise_map(image: DisplayImage) -> tuple[np.ndarray, np.ndarray]:
    """Local pixel noise over the sky and glow, and where enough of the window is sky."""
    lum = filled_luminance(image)
    keep = sky_mask(image)
    half = NOISE_WINDOW // 2 + 1
    hp = lum - par_filter(nd.median_filter, lum, 1, size=3)
    num = par_filter(
        nd.uniform_filter, np.where(keep, hp * hp, 0.0).astype(np.float32), half, size=NOISE_WINDOW
    )
    den = par_filter(nd.uniform_filter, keep.astype(np.float32), half, size=NOISE_WINDOW)
    cover = den >= 0.5
    return np.sqrt(np.maximum(num, 0.0) / np.maximum(den, 1e-6)), cover & keep


class _Patch(NamedTuple):
    area: int  # source pixels
    inside: float  # noise inside the boundary, in the sky's noise
    outside: float  # noise outside the boundary, in the sky's noise
    centre: tuple[int, int]  # source position


def _pasted(
    image: DisplayImage,
    noise: np.ndarray,
    sky: np.ndarray,
    lab: np.ndarray,
    j: int,
    box: tuple[slice, slice],
    sigma: float,
) -> _Patch | None:
    """Quiet area ``j`` as a pasted patch, or None when the noise does not step up across
    its boundary (or the bands are too small to tell)."""
    h, w = lab.shape
    y0, y1 = max(box[0].start - BAND[1] - 1, 0), min(box[0].stop + BAND[1] + 1, h)
    x0, x1 = max(box[1].start - BAND[1] - 1, 0), min(box[1].stop + BAND[1] + 1, w)
    region = lab[y0:y1, x0:x1] == j
    d_in = nd.distance_transform_edt(region)
    d_out = nd.distance_transform_edt(~region)
    local_noise, local_sky = noise[y0:y1, x0:x1], sky[y0:y1, x0:x1]
    inside = region & (d_in >= BAND[0]) & (d_in <= BAND[1])
    outside = ~region & local_sky & (d_out >= BAND[0]) & (d_out <= BAND[1])
    if inside.sum() < MIN_REGION or outside.sum() < MIN_REGION:
        return None
    n_in, n_out = float(np.median(local_noise[inside])), float(np.median(local_noise[outside]))
    if n_out < STEP * max(n_in, 1e-12):
        return None
    yy, xx = np.nonzero(region)
    area = int(region.sum()) * image.block**2
    centre = image.to_source(y0 + float(yy.mean()), x0 + float(xx.mean()))
    return _Patch(area, n_in / sigma, n_out / sigma, centre)


@register("texture", ids=("texture:flat_patch",))
def measure(image: DisplayImage) -> list[Measure]:
    """The area of the largest pasted smooth patch."""
    mid = "texture:flat_patch"
    noise, sky = noise_map(image)
    n_sky = int(sky.sum())
    if n_sky < MIN_SKY:
        return [Measure(mid, None, n_sky, MIN_SKY, "too little sky to set the noise scale")]
    sigma = float(np.median(noise[sky]))
    lab, k = nd.label(sky & (noise < FLAT_FRACTION * sigma), structure=EIGHT)
    area = np.bincount(lab.ravel(), minlength=k + 1)
    area[0] = 0
    boxes = nd.find_objects(lab)
    found = []
    for j in np.nonzero(area >= MIN_REGION)[0]:
        patch = _pasted(image, noise, sky, lab, j, boxes[j - 1], sigma)
        if patch is not None:
            found.append(patch)
    if not found:
        largest = int(area.max()) * image.block**2 if k else 0
        detail = (
            f"no area with noise below {FLAT_FRACTION:g} of the sky's ({sigma:.5f}) and a step "
            f"of {STEP:g} across its boundary ({k} quieter areas, largest {largest} px)"
        )
        return [Measure(mid, 0.0, n_sky, MIN_SKY, detail, (), "px")]
    found.sort(key=lambda p: -p.area)
    detail = (
        f"{len(found)} pasted patches (noise inside / outside {BAND[0]}-{BAND[1]} px of the "
        f"boundary, in the sky's {sigma:.5f}): "
        + "; ".join(f"{p.centre} {p.area} px {p.inside:.3f} / {p.outside:.2f}" for p in found[:8])
    )
    worst = tuple(p.centre for p in found[:8])
    return [Measure(mid, float(found[0].area), n_sky, MIN_SKY, detail, worst, "px")]
