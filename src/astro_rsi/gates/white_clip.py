"""white_clip: burnt highlights other than star cores.

``white_clip`` (fraction): the share of the pixels with data that sit at 1.0
(within half a 16-bit step) in all three channels and do not belong to a star
core. An 8-connected clipped region counts as a star core when it is compact:
an equivalent radius (the radius of a disc of its area) of at most 40 px at
REFERENCE_SCALE, which leaves room for the white cores of the brightest field
stars, and an extent of at most three diameters (plus 2 px), which leaves room
for short clipped diffraction-spike roots. Every other clipped pixel (a burnt
galaxy core, nebula or sky) counts. The worst places are the centres of the
counted regions, largest first.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as nd

from ._common import label_stats, pixel_test, worst_points
from .base import DisplayImage, Measure, register

MIN_PIXELS = 10_000
CLIP = 1.0 - 0.5 / 65535.0
MAX_CORE_RADIUS = 40  # px at REFERENCE_SCALE


@register("white_clip")
def measure(image: DisplayImage) -> list[Measure]:
    """The share of clipped pixels outside compact star cores."""
    a = image.rgb
    n = int(image.valid_mask.sum())
    clipped = pixel_test(a, lambda s: s.min(axis=2) >= CLIP) & image.valid_mask
    total = int(clipped.sum())
    if total == 0:
        detail = "no pixel with data at 1.0 in all channels"
        return [Measure("white_clip", 0.0, n, MIN_PIXELS, detail, (), "fraction")]
    lab, k = nd.label(clipped, structure=np.ones((3, 3), bool))
    del clipped
    area, centres, slices = label_stats(lab, k)
    del lab
    max_radius = image.px(MAX_CORE_RADIUS)
    not_core = np.zeros(k + 1, bool)
    for j in range(k):
        s = slices[j]
        extent = max(s[0].stop - s[0].start, s[1].stop - s[1].start)
        radius = math.sqrt(area[j] / math.pi)
        not_core[j + 1] = radius > max_radius or extent > 6 * radius + 2
    counted = int(area[not_core[1:]].sum())
    worst: tuple[tuple[int, int], ...] = ()
    if counted:
        where = [centres[j] for j in np.flatnonzero(not_core[1:])]
        rows = np.array([c[0] for c in where])
        cols = np.array([c[1] for c in where])
        worst = worst_points(image, rows, cols, area[not_core[1:]])
    detail = (
        f"{counted} pixels at 1.0 outside star cores ({total} clipped in all, "
        f"{int(not_core.sum())} non-stellar regions of {k})"
    )
    return [Measure("white_clip", counted / max(n, 1), n, MIN_PIXELS, detail, worst, "fraction")]
