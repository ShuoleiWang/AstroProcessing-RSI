"""green_stars: green star cores.

``green_stars`` (fraction): the share of the measured stars whose core is
green. Measured are the star-like sources of the star finder (compact and
round, so no bright star whose halo would fill the ring) with a display peak
at least MIN_PEAK above the mesh background, thinned evenly to about MAX_STARS.
A star's light is the mean of its central CORE x CORE pixels minus its local
background, the median of a ring RING px out (pixels at REFERENCE_SCALE; at
least 1 px of core and a 2 to 4 px ring on a coarser image); taking the light
above the local background keeps a neighbour's tint or a coloured fringe out.
A star is green when its G exceeds GREEN_RATIO x mean(R, B); stars whose G or
mean(R, B) is not above the background are skipped. NOT_MEASURED when the star
finder fails or fewer than MIN_STARS stars are measured. The worst places are
the greenest of the green stars.
"""

from __future__ import annotations

import numpy as np

from ._common import find_stars
from .base import DisplayImage, Measure, not_measured, register

GREEN_RATIO = 1.06  # G 6 % above mean(R, B): clearly green
MIN_PEAK = 0.03  # display level above the mesh background
MIN_STARS = 30
MAX_STARS = 3000
CORE = 3  # px at REFERENCE_SCALE
RING = (4.0, 8.0)  # px at REFERENCE_SCALE


@register("green_stars")
def measure(image: DisplayImage) -> list[Measure]:
    """The share of star cores with G above GREEN_RATIO x mean(R, B)."""
    st = find_stars(image)
    if st.error:
        return [not_measured("green_stars", f"star finder failed: {st.error}")]
    a = image.rgb
    h, w = a.shape[:2]
    idx = np.flatnonzero(st.starlike & (st.peak >= MIN_PEAK))
    idx = idx[:: max(len(idx) // MAX_STARS, 1)]
    ratios, pos = [], []
    half = max(1, int(round(image.px(CORE) / 2 - 0.5)))  # core half width
    r_in = max(2.0, image.px(RING[0]))
    r_out = max(r_in + 2.0, image.px(RING[1]))
    m = int(np.ceil(r_out))  # window half width
    yy, xx = np.ogrid[-m : m + 1, -m : m + 1]
    ring = (np.hypot(yy, xx) >= r_in) & (np.hypot(yy, xx) <= r_out)
    core = slice(m - half, m + half + 1)
    for i in idx:
        x, y = int(round(st.x[i])), int(round(st.y[i]))
        if y < m or x < m or y + m + 1 > h or x + m + 1 > w:
            continue
        window = a[y - m : y + m + 1, x - m : x + m + 1]
        background = np.median(window[ring], axis=0)
        light = window[core, core].reshape(-1, 3).mean(axis=0) - background
        rb = 0.5 * (light[0] + light[2])
        if light[1] <= 0 or rb <= 0:
            continue
        ratios.append(float(light[1] / rb))
        pos.append((y, x))
    n = len(ratios)
    if n == 0:
        detail = f"no star peak {MIN_PEAK} above the background"
        return [Measure("green_stars", None, 0, MIN_STARS, detail)]
    r = np.array(ratios)
    green = r > GREEN_RATIO
    o = np.argsort(-r)[:8]
    worst = tuple(image.to_source(*pos[i]) for i in o if green[i])
    detail = (
        f"{int(green.sum())} of {n} star peaks with G > {GREEN_RATIO} x mean(R, B); "
        f"median G/mean(R,B) {float(np.median(r)):.3f}"
    )
    return [Measure("green_stars", float(green.mean()), n, MIN_STARS, detail, worst, "fraction")]
