"""star_saturation: how colourful the stars are, by brightness.

For each star-like source of the star finder (compact, round, away from the
border and from areas without data), the R, G and B light within a radius of
2 x its half-light radius + 1 px (3 to 20 px) is summed above a background
taken as the median of a ring 2 to 6 px beyond that radius; the source's
saturation is (max - min) / max of the three sums. Sources are grouped by their
display peak above the mesh background; a class with many sources is thinned
evenly to about PER_CLASS.

Result ids ``star_saturation:<low>-<high>`` (saturation, 0 grey to 1 a pure
colour): the median saturation of the class, for peaks 0.08-0.20, 0.20-0.45,
0.45-0.80 and from 0.80 (id ``star_saturation:0.80-``). Too low reads as
grey stars, too high as painted ones. NOT_MEASURED when the star finder fails
or a class holds fewer than MIN_STARS measured stars. The worst places are the
most saturated stars.
"""

from __future__ import annotations

import numpy as np

from ._common import find_stars
from .base import DisplayImage, Measure, not_measured, register

# display peak above the mesh background; the last class is open above 0.80
CLASSES = ((0.08, 0.20), (0.20, 0.45), (0.45, 0.80), (0.80, 2.0))
IDS = tuple(
    f"star_saturation:{lo:.2f}-{hi:.2f}" if hi < 2 else f"star_saturation:{lo:.2f}-"
    for lo, hi in CLASSES
)
MIN_STARS = 20
PER_CLASS = 400  # a class with more sources is thinned to every k-th, about this many


def _star_light(a: np.ndarray, x: float, y: float, r: int) -> np.ndarray | None:
    """R, G, B sums within ``r`` px of (x, y) above the median of the ring from r + 2 to
    r + 6 px; None if the ring leaves the image."""
    xi, yi = int(round(x)), int(round(y))
    h, w = a.shape[:2]
    if yi - r - 6 < 0 or xi - r - 6 < 0 or yi + r + 7 > h or xi + r + 7 > w:
        return None
    core = a[yi - r : yi + r + 1, xi - r : xi + r + 1]
    yy, xx = np.ogrid[-r : r + 1, -r : r + 1]
    window = a[yi - r - 6 : yi + r + 7, xi - r - 6 : xi + r + 7]
    wy, wx = np.ogrid[-r - 6 : r + 7, -r - 6 : r + 7]
    background = np.median(window[np.hypot(wy, wx) > r + 2], axis=0)
    return (core[np.hypot(yy, xx) <= r] - background).sum(axis=0)


@register("star_saturation", ids=IDS)
def measure(image: DisplayImage) -> list[Measure]:
    """The median colour saturation of the stars in each peak class."""
    st = find_stars(image)
    if st.error:
        return [not_measured(i, f"star finder failed: {st.error}") for i in IDS]
    a = image.rgb
    out = []
    for mid, (lo, hi) in zip(IDS, CLASSES, strict=True):
        idx = np.flatnonzero(st.starlike & (st.peak >= lo) & (st.peak < hi))
        sats, pos = [], []
        for i in idx[:: max(len(idx) // PER_CLASS, 1)]:
            radius = int(np.clip(2 * st.r50[i] + 1, 3, 20))
            f = _star_light(a, st.x[i], st.y[i], radius)
            if f is None or f.max() <= 0:
                continue
            sats.append(float((f.max() - f.min()) / f.max()))
            pos.append((st.y[i], st.x[i]))
        if not sats:
            out.append(
                Measure(
                    mid,
                    None,
                    0,
                    MIN_STARS,
                    f"no star of peak {lo:.2f}-{hi:.2f} ({len(idx)} sources)",
                )
            )
            continue
        v = float(np.median(sats))
        o = np.argsort(sats)[::-1][:8]
        worst = tuple(image.to_source(*pos[i]) for i in o)
        p25, p75 = np.percentile(sats, [25, 75])
        out.append(
            Measure(
                mid,
                v,
                len(sats),
                MIN_STARS,
                f"median of {len(sats)} stars (p25 {p25:.2f}, p75 {p75:.2f}); most saturated first",
                worst,
                "saturation",
            )
        )
    return out
