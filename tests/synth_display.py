"""Synthetic display images for the gate tests (built in the test, never stored)."""

from __future__ import annotations

import numpy as np

from astro_rsi.gates import DisplayImage

SCALE = 0.648


def sky(
    h: int, w: int, level: float = 0.10, noise: float = 0.003, colour=(1.0, 1.0, 1.0), seed: int = 1
) -> np.ndarray:
    """A flat sky at ``level`` times ``colour`` with Gaussian noise (not clipped)."""
    rng = np.random.default_rng(seed)
    a = np.empty((h, w, 3), np.float32)
    for k in range(3):
        a[..., k] = level * colour[k] + rng.normal(0.0, noise, (h, w))
    return a


def add_star(
    a: np.ndarray, y: float, x: float, peak: float, sigma: float = 1.6, colour=(1.0, 1.0, 1.0)
) -> None:
    """Add a Gaussian star of ``peak`` times ``colour`` at (y, x), in place."""
    r = int(6 * sigma) + 2
    y0, y1 = max(int(y) - r, 0), min(int(y) + r + 1, a.shape[0])
    x0, x1 = max(int(x) - r, 0), min(int(x) + r + 1, a.shape[1])
    yy, xx = np.mgrid[y0:y1, x0:x1]
    g = peak * np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / (2 * sigma**2))
    for k in range(3):
        a[y0:y1, x0:x1, k] += g * colour[k]


def star_field(
    a: np.ndarray, n: int, seed: int = 2, peak=(0.1, 0.9), colour=(1.0, 1.0, 1.0), margin: int = 40
) -> list[tuple[float, float, float]]:
    """Add ``n`` stars at random places and peaks, in place; returns their (y, x, peak)."""
    rng = np.random.default_rng(seed)
    out = []
    h, w = a.shape[:2]
    for _ in range(n):
        y, x = rng.uniform(margin, h - margin), rng.uniform(margin, w - margin)
        p = float(rng.uniform(*peak))
        add_star(a, y, x, p, colour=colour)
        out.append((y, x, p))
    return out


def add_bright_star(
    a: np.ndarray,
    y: float,
    x: float,
    core: float = 9.0,
    amp32: float = 0.40,
    slope: float = -2.6,
    reach: float = 600.0,
) -> None:
    """Add a white clipped core of radius ``core`` and a power-law glow
    amp32 * (r / 32) ** slope above the sky, in place."""
    h, w = a.shape[:2]
    y0, y1 = max(int(y - reach), 0), min(int(y + reach) + 1, h)
    x0, x1 = max(int(x - reach), 0), min(int(x + reach) + 1, w)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    r = np.hypot(yy - y, xx - x)
    glow = amp32 * (np.maximum(r, core) / 32.0) ** slope
    glow[r <= core] = 1.0
    a[y0:y1, x0:x1] += glow[..., None]


def image(a: np.ndarray, scale: float = SCALE) -> DisplayImage:
    """``a`` clipped to [0, 1] as a `DisplayImage`."""
    return DisplayImage(np.clip(a, 0.0, 1.0), scale)
