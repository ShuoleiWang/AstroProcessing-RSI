"""empty_frame: an empty border left in the picture.

``empty_frame`` (fraction): the share of all pixels that sit at the floor in
every channel, in a region connected to the frame's edge: a mosaic's or a
registration's empty border, at 0 or lifted to 1/65535. A finished picture is
cropped to its data. The floor is black_clip's FLOOR, or 1.25 times the
samples' own step for 8-bit data. The share is read from the pixels, not from
the valid mask, because the viewer sees the pixels; the mask's own no-data
share is named in the detail. Floor pixels inside the picture (a crushed
shadow) are ``black_clip``'s. The worst places are the three largest regions.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as nd

from ._common import FLOOR, pixel_test
from .base import DisplayImage, Measure, register

MIN_PIXELS = 10_000


def _place(rr: np.ndarray, cc: np.ndarray) -> tuple[float, float]:
    """The region's pixel nearest its centre (the centre of a band along two edges lies
    outside it)."""
    k = int(np.argmin((rr - rr.mean()) ** 2 + (cc - cc.mean()) ** 2))
    return float(rr[k]), float(cc[k])


@register("empty_frame", ids=("empty_frame",))
def measure(image: DisplayImage) -> list[Measure]:
    """The share of pixels in floor regions that touch the frame's edge."""
    a = image.rgb
    h, w = a.shape[:2]
    floor = max(FLOOR, 1.25 * image.quantum)
    at_floor = pixel_test(a, lambda s: (s <= floor).all(axis=2))
    lab, _ = nd.label(at_floor)
    del at_floor
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    edge = edge[edge > 0]
    nodata = (
        ""
        if image.valid is None
        else f"; the validity mask marks {1.0 - float(image.valid.mean()):.4f} without data"
    )
    if edge.size == 0:
        detail = f"no floor region touches the edge{nodata}"
        return [Measure("empty_frame", 0.0, h * w, MIN_PIXELS, detail, (), "fraction")]
    rr, cc = np.nonzero(np.isin(lab, edge))
    ids = np.searchsorted(edge, lab[rr, cc])
    del lab
    size = np.bincount(ids, minlength=edge.size)
    order = np.argsort(size, kind="stable")[::-1]
    worst = tuple(image.to_source(*_place(rr[ids == j], cc[ids == j])) for j in order[:3])
    share = rr.size / (h * w)
    detail = (
        f"{rr.size} of {h * w} pixels at the floor in every channel in {edge.size} region(s) "
        f"touching the edge, the largest {int(size[order[0]])} px{nodata}"
    )
    return [Measure("empty_frame", share, h * w, MIN_PIXELS, detail, worst, "fraction")]
