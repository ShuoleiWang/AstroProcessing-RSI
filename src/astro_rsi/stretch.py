"""One tone curve for several linear planes, each from its own sky.

    y = floor + (1 - floor) * MTF(m, clip((x - shadows) / span, 0, 1))

MTF is PixInsight's midtones transfer function. Each plane has its own shadows point,
the same distance below its sky: six sigmas of the noisiest plane, so no plane's sky
noise is clipped and every plane's sky lands on the same display level. ``span`` and
the midtones balance ``m`` are shared, so the planes keep their relative gains: the sky
comes out neutral, the colours stay as the planes hold them. The floor of one 16-bit
step keeps any pixel from being written as 0.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

SHADOW_SIGMAS = 6.0
FLOOR = 1.0 / 65535.0  # one 16-bit step
_ROWS = 256  # rows converted at a time


@dataclass(frozen=True)
class Stretch:
    shadows: tuple[float, ...]  # ADU, one per plane
    span: float  # ADU from a plane's shadows to white
    midtones: float  # the balance m, in (0, 1)
    sky_display: float  # the display level every plane's sky lands on


def mtf(m: float, x: np.ndarray) -> np.ndarray:
    """PixInsight's midtones transfer function: 0 at 0, 0.5 at ``m``, 1 at 1."""
    return (m - 1.0) * x / ((2.0 * m - 1.0) * x - m)


def fit_stretch(
    skies: Sequence[float], noises: Sequence[float], peaks: Sequence[float], sky_display: float
) -> Stretch:
    """The curve for planes with these sky levels, per-pixel sky noises and largest values
    (ADU): white is the largest value above any plane's shadows. ValueError when no plane
    rises above its sky."""
    depth = SHADOW_SIGMAS * max(noises)
    shadows = tuple(float(sky - depth) for sky in skies)
    span = max(peak - low for peak, low in zip(peaks, shadows, strict=True))
    if not span > depth:
        raise ValueError(f"nothing in the data rises above the sky (largest value {max(peaks):g})")
    x = depth / span
    y = (sky_display - FLOOR) / (1.0 - FLOOR)
    if not 0.0 < y < 1.0:
        raise ValueError(f"sky display level {sky_display} outside ({FLOOR:.2g}, 1)")
    midtones = x * (y - 1.0) / (2.0 * x * y - x - y)  # MTF(midtones, x) = y
    return Stretch(shadows, float(span), float(midtones), sky_display)


def apply_stretch(plane: np.ndarray, shadows: float, stretch: Stretch) -> np.ndarray:
    """``plane`` (ADU, H x W) as float32 display values in [floor, 1]; a pixel that is not
    a number goes to the floor."""
    out = np.empty(plane.shape, np.float32)
    for r in range(0, plane.shape[0], _ROWS):
        x = (plane[r : r + _ROWS].astype(np.float64) - shadows) / stretch.span
        x = np.clip(np.nan_to_num(x, nan=0.0), 0.0, 1.0)
        out[r : r + _ROWS] = FLOOR + (1.0 - FLOOR) * mtf(stretch.midtones, x)
    return out
