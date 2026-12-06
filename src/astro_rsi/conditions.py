"""Measure the masters of a handoff: sky level and noise, stars, saturation, sampling, channel set.

Nothing about the data is assumed; every value comes from the pixels and the WCS. The
sampling is chosen to stay statistically sound and under about 10 s per 26-megapixel channel:

- Sky level and noise use 128-pixel tiles read at every second pixel on each axis. That is a
  subset of pixels, not a resampling, so the per-pixel value distribution (and therefore the
  per-pixel noise) is unchanged.
- Star FWHM and ellipticity are medians over the ``MAX_FIT_STARS`` brightest usable stars
  (``star_count`` counts all usable ones), after a 3-sigma clip of the fitted FWHMs that drops
  compact galaxies and blends; at least ``MIN_STARS`` fits must remain, else FWHM is None.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import numpy as np
import sep
from astropy.io import fits
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

from .contracts import (
    EMISSION_LINES,
    Channel,
    ChannelConditions,
    Conditions,
    Handoff,
    Sampling,
)

MIN_STARS = 20
# Below about 50 sigma, noise widens the fits and makes them look elongated (measured on a real
# master: 10-20 sigma stars read 14 % wider and 0.05 more elliptical than stars above 50 sigma).
MIN_PEAK_SIGMA = 50.0
MAX_FIT_STARS = 300
# Flat cores below this fraction of the brightest flat core are extended emission, not saturation.
SATURATION_CLUSTER = 0.5
# SEP's extraction slows far faster than linearly with the number of objects in one call (a dense
# 96-megapixel star field: no result in 25 min whole, 46 s in 2048-row strips, 23 s in 1024-row
# ones), so large images are extracted in strips of rows; each object is kept from the strip
# whose core rows hold its centroid.
STRIP_ROWS = 1024
STRIP_OVERLAP = 128
_TILE = 128
_MAD = 1.4826  # median absolute deviation -> standard deviation of a normal distribution
_GAUSS_FWHM = 2.0 * math.sqrt(2.0 * math.log(2.0))  # FWHM of a Gaussian of unit sigma

# Line sets with a standard name, in any order of the lines.
_LINE_SETS = {
    frozenset({"SII", "Ha", "OIII"}): "SHO",
    frozenset({"Ha", "OIII"}): "HOO",
}
# Broadband sets a line set may carry for star colour, named "SHO+RGB".
_CARRIED_BROADBAND = ("RGB", "LRGB")


@dataclass(frozen=True)
class _Stars:
    """What the star measurement of one channel found."""

    usable: int  # isolated, unsaturated, bright enough, whole stamp inside the frame
    fwhm: float | None
    ellipticity: float | None
    saturation: float | None
    saturated_fraction: float
    xy: np.ndarray  # (n, 2) positions of the fitted stars
    aperture: float  # photometry radius for the relative S/N, pixels


_NO_STARS = _Stars(0, None, None, None, 0.0, np.zeros((0, 2)), 0.0)


def _read(path: Path) -> np.ndarray:
    """The first image HDU as float32."""
    with fits.open(path, memmap=False) as hdul:
        for hdu in hdul:
            if hdu.data is not None:
                return np.asarray(hdu.data, dtype=np.float32)
    raise ValueError(f"{path.name}: no image data")


def _no_data_to_nan(data: np.ndarray) -> np.ndarray:
    """Float32 copy with no-data pixels as NaN: non-finite ones and exact zeros (a mosaic canvas
    filled with 0 outside its coverage)."""
    a = np.array(data, dtype=np.float32, copy=True)
    a[a == 0.0] = np.nan
    return a


# --------------------------------------------------------------------------
# Sky
# --------------------------------------------------------------------------


def _tile_view(data: np.ndarray, step: int) -> tuple[np.ndarray, int, int]:
    """The image cut into ``_TILE``-pixel tiles read at every ``step``-th pixel, one tile per
    row, with the number of tile rows and columns (one tile for an image smaller than a tile)."""
    ny, nx = data.shape[0] // _TILE, data.shape[1] // _TILE
    if ny == 0 or nx == 0:
        return data[None, ::step, ::step].reshape(1, -1).astype(np.float32), 1, 1
    view = data[: ny * _TILE : step, : nx * _TILE : step]
    t = _TILE // step
    return (
        view.reshape(ny, t, nx, t).transpose(0, 2, 1, 3).reshape(ny * nx, t * t).astype(np.float32),
        ny,
        nx,
    )


def _clipped(values: np.ndarray, sigma: float = 3.0, iterations: int = 5) -> np.ndarray:
    """Row-wise iterative sigma clipping about the median, with the MAD as the scale; clipped
    values become NaN."""
    v = values.copy()
    for _ in range(iterations):
        med = np.nanmedian(v, axis=1, keepdims=True)
        mad = _MAD * np.nanmedian(np.abs(v - med), axis=1, keepdims=True)
        out = np.abs(v - med) > sigma * mad
        if not out.any():
            break
        v[out] = np.nan
    return v


def _plane_residual_noise(tile: np.ndarray) -> float:
    """1.4826 x MAD of a tile's finite pixels about their best-fit plane."""
    yy, xx = np.indices(tile.shape)
    ok = np.isfinite(tile)
    design = np.column_stack([xx[ok], yy[ok], np.ones(ok.sum())])
    coef, *_ = np.linalg.lstsq(design, tile[ok], rcond=None)
    r = tile[ok] - design @ coef
    return _MAD * float(np.median(np.abs(r - np.median(r))))


def _noise_correlation(data: np.ndarray, tiles: np.ndarray, nx: int) -> float | None:
    """Median over up to 64 sky tiles (indices into the tile grid) of the per-pixel noise over
    the neighbour-difference noise; None when no tile has a neighbour spread."""
    ratios = []
    for tile_index in tiles[:64]:
        r0, c0 = (int(tile_index) // nx) * _TILE, (int(tile_index) % nx) * _TILE
        tile = data[r0 : r0 + _TILE, c0 : c0 + _TILE].astype(np.float64)
        med, mad = np.nanmedian(tile), _MAD * np.nanmedian(np.abs(tile - np.nanmedian(tile)))
        tile = np.where(np.abs(tile - med) > 3 * mad, np.nan, tile)
        scatter = []
        for axis in (0, 1):
            d = np.diff(tile, axis=axis)
            d = d[np.isfinite(d)]
            if d.size > 100:
                scatter.append(_MAD * float(np.median(np.abs(d))) / math.sqrt(2.0))
        spread = math.sqrt(0.5 * (scatter[0] ** 2 + scatter[1] ** 2)) if len(scatter) == 2 else 0.0
        if spread > 0:  # a flat tile has no neighbour spread: not measured
            ratios.append(_plane_residual_noise(tile) / spread)
    return float(np.median(ratios)) if ratios else None


def _measure_sky(data: np.ndarray) -> tuple[float, float, float | None]:
    """Sky level, per-pixel sky noise and the noise-correlation ratio.

    Tiles that are at least 95 % finite are sigma-clipped (3 sigma about the median, MAD scale)
    to drop stars; the faintest quarter of tiles is the sky, so an object filling up to three
    quarters of the frame does not raise it. Level = median of those tiles' clipped medians.
    Noise = median over the same tiles of 1.4826 x MAD about a fitted plane: the per-pixel
    standard deviation, including the correlation that registration's interpolation puts
    between neighbours (a neighbour-difference estimator reads low on such data; its ratio to
    ours is the third value).
    """
    step = 2
    tiles, ny, nx = _tile_view(data, step)
    finite = np.isfinite(tiles).mean(axis=1) >= 0.95
    if not finite.any():
        raise ValueError("no tile is 95 % finite: cannot measure the sky")
    index = np.flatnonzero(finite)
    clipped = _clipped(tiles[index])
    levels = np.nanmedian(clipped, axis=1)
    order = np.argsort(levels)
    sky = order[: max(1, len(order) // 4)]
    level = float(np.median(levels[sky]))
    t = _TILE // step
    noise = float(np.median([_plane_residual_noise(clipped[i].reshape(t, t)) for i in sky]))
    if not noise > 1e-7 * max(abs(level), 1.0):  # below float32 resolution of the level
        raise ValueError(
            "sky noise is zero: the sky tiles hold no varying data, nothing to measure"
        )
    correlation = _noise_correlation(data, index[sky], nx) if ny > 1 or nx > 1 else None
    return level, noise, correlation


# --------------------------------------------------------------------------
# Stars
# --------------------------------------------------------------------------


def _moffat(p: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Elliptical Moffat profile on a constant; ``p`` = (constant, amplitude, x0, y0, axis a,
    axis b, angle, beta)."""
    c, amp, x0, y0, ax, ay, theta, beta = p
    ct, st = math.cos(theta), math.sin(theta)
    u = (x - x0) * ct + (y - y0) * st
    v = -(x - x0) * st + (y - y0) * ct
    return c + amp * (1.0 + (u / ax) ** 2 + (v / ay) ** 2) ** (-beta)


def _fit_star(stamp: np.ndarray, x0: float, y0: float, fwhm0: float) -> tuple[float, float] | None:
    """Elliptical Moffat fit with free beta (a Gaussian is its large-beta limit), sampled at
    pixel centres; returns (geometric-mean FWHM, ellipticity) or None."""
    yy, xx = np.indices(stamp.shape, dtype=np.float64)
    peak = float(stamp.max())
    a0 = fwhm0 / (2.0 * math.sqrt(2.0 ** (1.0 / 3.0) - 1.0))
    r = stamp.shape[0] / 2.0
    p0 = np.array([0.0, peak, x0, y0, a0, a0, 0.0, 3.0])
    lo = np.array([-abs(peak), 0.0, x0 - 2, y0 - 2, 0.2, 0.2, -math.pi, 1.0])
    hi = np.array([abs(peak), 10 * abs(peak) + 1, x0 + 2, y0 + 2, 10 * r, 10 * r, math.pi, 60.0])
    try:
        fit = least_squares(
            lambda p: (_moffat(p, xx, yy) - stamp).ravel(),
            p0,
            bounds=(lo, hi),
            x_scale="jac",
            max_nfev=200,
        )
    except (ValueError, FloatingPointError):
        return None
    if not fit.success:
        return None
    _, amp, _, _, ax, ay, _, beta = fit.x
    k = 2.0 * math.sqrt(2.0 ** (1.0 / beta) - 1.0)
    fa, fb = k * ax, k * ay
    if not (amp > 0 and 0.5 <= fa <= 2 * r and 0.5 <= fb <= 2 * r):
        return None
    return math.sqrt(fa * fb), 1.0 - min(fa, fb) / max(fa, fb)


def _plateau(stamp: np.ndarray, sky: float) -> tuple[float, bool]:
    """Peak of a stamp and whether at least 5 pixels lie within 1 % of the peak height: a flat
    core."""
    peak = float(np.nanmax(stamp))
    count = int(np.count_nonzero(stamp >= peak - 0.01 * (peak - sky)))
    return peak, count >= 5


def _extract_sources(
    sub: np.ndarray, thresh: float, noise: float, mask: np.ndarray | None = None
) -> np.ndarray:
    """``sep.extract`` (minimum area 5 pixels) over strips of ``STRIP_ROWS`` rows that overlap
    by ``STRIP_OVERLAP``; an object is kept from the strip whose core rows hold its centroid,
    with its row coordinates shifted back."""
    h = sub.shape[0]
    if mask is None:
        mask = np.zeros(sub.shape, bool)
    if h <= STRIP_ROWS + 2 * STRIP_OVERLAP:
        return sep.extract(sub, thresh, err=noise, mask=mask, minarea=5)
    parts = []
    for top in range(0, h, STRIP_ROWS):
        r0, r1 = max(0, top - STRIP_OVERLAP), min(h, top + STRIP_ROWS + STRIP_OVERLAP)
        objects = sep.extract(
            np.ascontiguousarray(sub[r0:r1]),
            thresh,
            err=noise,
            mask=np.ascontiguousarray(mask[r0:r1]),
            minarea=5,
        )
        for name in ("y", "ymin", "ymax", "ycpeak", "ypeak"):
            objects[name] += r0
        parts.append(objects[(objects["y"] >= top - 0.5) & (objects["y"] < top + STRIP_ROWS - 0.5)])
    return np.concatenate(parts)


def _subtract_background(data: np.ndarray, sky: float) -> tuple[np.ndarray, np.ndarray]:
    """(no-data mask, the image minus SEP's 64-pixel background with no-data pixels at 0)."""
    mask = ~np.isfinite(data)
    work = np.ascontiguousarray(np.where(mask, sky, data), dtype=np.float32)
    background = sep.Background(work, mask=mask, bw=64, bh=64, fw=3, fh=3)
    sub = work - background.back()
    sub[mask] = 0.0
    return mask, sub


def _detect(sub: np.ndarray, noise: float, mask: np.ndarray) -> np.ndarray | None:
    """SEP objects at the lowest of 5, 10, 20, 40 sigma that does not overflow SEP's buffers."""
    sep.set_extract_pixstack(max(300000, sub.size // 10))
    sep.set_sub_object_limit(4096)
    for thresh in (5.0, 10.0, 20.0, 40.0):
        try:
            return _extract_sources(sub, thresh, noise, mask)
        except Exception:  # SEP raises a bare Exception on pixel-stack or deblend overflow
            continue
    return None


def _saturation(
    objects: np.ndarray, data: np.ndarray, sky: float, noise: float, radius: int, mask: np.ndarray
) -> tuple[float | None, float, float, set[int]]:
    """Saturation from flat-topped cores among the 200 brightest detections.

    Returns (saturation level or None, saturated fraction of the finite pixels, the ceiling a
    usable star's peak must stay under, the indices of the flat-topped objects).
    """
    plateaus = []
    flat_index = set()
    for i in np.argsort(objects["peak"])[::-1][:200]:
        x, y = int(round(objects["x"][i])), int(round(objects["y"][i]))
        stamp = data[max(0, y - radius) : y + radius + 1, max(0, x - radius) : x + radius + 1]
        if stamp.size == 0 or not np.isfinite(stamp).any() or objects["peak"][i] < 50 * noise:
            continue
        peak, flat = _plateau(stamp, sky)
        if flat:
            plateaus.append(peak)
            flat_index.add(int(i))
    # Saturated cores sit near one level; a broad, bright nebula is flat within a star stamp at a
    # much lower level and is not a star core (it would set the ceiling far below the stars').
    if plateaus:
        top = max(plateaus)
        plateaus = [p for p in plateaus if p >= SATURATION_CLUSTER * top]
    if len(plateaus) < 3:
        return None, 0.0, math.inf, flat_index
    level = float(np.median(plateaus))
    finite_count = int(np.count_nonzero(~mask))
    fraction = float(np.count_nonzero(data >= 0.99 * min(plateaus))) / max(1, finite_count)
    return level, fraction, 0.8 * min(plateaus), flat_index


def _usable_stars(
    objects: np.ndarray,
    data: np.ndarray,
    sub: np.ndarray,
    good: np.ndarray,
    sky: float,
    noise: float,
    ceiling: float,
    flat_index: set[int],
    radius: int,
    fwhm0: float,
) -> list[int]:
    """Indices of the usable stars: unflagged, bright enough, unsaturated, isolated, not flat
    topped, with a whole finite stamp inside the frame."""
    h, w = data.shape
    x, y = objects["x"], objects["y"]
    tree = cKDTree(np.column_stack([x, y]))
    dist, _ = tree.query(np.column_stack([x, y]), k=2)
    nearest = dist[:, 1] if len(objects) > 1 else np.full(len(objects), np.inf)
    candidate = (
        good
        & (objects["peak"] >= MIN_PEAK_SIGMA * noise)
        & (objects["peak"] + sky < ceiling)
        & (nearest > radius + 2 * fwhm0)
        & (x >= radius)
        & (y >= radius)
        & (x <= w - 1 - radius)
        & (y <= h - 1 - radius)
    )
    usable = []
    for i in np.flatnonzero(candidate):
        if int(i) in flat_index:
            continue
        cx, cy = int(round(x[i])), int(round(y[i]))
        rows = slice(cy - radius, cy + radius + 1)
        cols = slice(cx - radius, cx + radius + 1)
        if np.isfinite(data[rows, cols]).all() and not _plateau(sub[rows, cols], 0.0)[1]:
            usable.append(int(i))
    return usable


def _fit_stars(
    objects: np.ndarray, sub: np.ndarray, usable: list[int], radius: int, fwhm0: float
) -> tuple[list[float], list[float], list[tuple[float, float]]]:
    """Moffat fits of the ``MAX_FIT_STARS`` brightest usable stars (compact galaxies crowd the
    faint end of deep fields), 3-sigma clipped on FWHM: (FWHMs, ellipticities, positions)."""
    x, y = objects["x"], objects["y"]
    brightest = sorted(usable, key=lambda i: -float(objects["peak"][i]))[:MAX_FIT_STARS]
    fwhms, ells, xy = [], [], []
    for i in brightest:
        cx, cy = int(round(x[i])), int(round(y[i]))
        stamp = sub[cy - radius : cy + radius + 1, cx - radius : cx + radius + 1]
        result = _fit_star(
            stamp.astype(np.float64), x[i] - (cx - radius), y[i] - (cy - radius), fwhm0
        )
        if result is not None:
            fwhms.append(result[0])
            ells.append(result[1])
            xy.append((x[i], y[i]))
    if fwhms:
        f = np.asarray(fwhms)
        med = float(np.median(f))
        keep = np.abs(f - med) <= 3 * _MAD * float(np.median(np.abs(f - med))) + 1e-9
        fwhms, ells = list(f[keep]), list(np.asarray(ells)[keep])
        xy = [p for p, k in zip(xy, keep, strict=True) if k]
    return fwhms, ells, xy


def _measure_stars(data: np.ndarray, sky: float, noise: float) -> tuple[_Stars, np.ndarray]:
    """Stars detected with SEP on the background-subtracted image, and that image."""
    mask, sub = _subtract_background(data, sky)
    objects = _detect(sub, noise, mask)
    if objects is None or len(objects) == 0:
        return _NO_STARS, sub

    ab = np.sqrt(np.clip(objects["a"] * objects["b"], 0, None))
    good = (objects["flag"] == 0) & (ab > 0)
    fwhm0 = float(np.median(_GAUSS_FWHM * ab[good])) if good.any() else 3.0
    radius = int(min(30, max(5, math.ceil(2.5 * fwhm0))))
    saturation, fraction, ceiling, flat_index = _saturation(objects, data, sky, noise, radius, mask)
    usable = _usable_stars(objects, data, sub, good, sky, noise, ceiling, flat_index, radius, fwhm0)
    fwhms, ells, xy = _fit_stars(objects, sub, usable, radius, fwhm0)
    enough = len(fwhms) >= MIN_STARS
    stars = _Stars(
        usable=len(usable),
        fwhm=float(np.median(fwhms)) if enough else None,
        ellipticity=float(np.median(ells)) if enough else None,
        saturation=saturation,
        saturated_fraction=fraction,
        xy=np.asarray(xy, dtype=np.float64).reshape(-1, 2),
        aperture=2.0 * (float(np.median(fwhms)) if fwhms else fwhm0),
    )
    return stars, sub


# --------------------------------------------------------------------------
# One channel
# --------------------------------------------------------------------------


def _measure(channel: Channel) -> tuple[ChannelConditions, _Stars, np.ndarray]:
    """The conditions of one mono master, its star facts and its background-subtracted image."""
    data = _read(channel.path)
    if data.ndim != 2:
        raise ValueError(f"{channel.name}: not a mono image")
    data = _no_data_to_nan(data)
    level, noise, correlation = _measure_sky(data)
    stars, sub = _measure_stars(data, level, noise)
    scale = channel.pixel_scale_arcsec
    conditions = ChannelConditions(
        name=channel.name,
        sky_level_adu=level,
        sky_noise_adu=noise,
        star_count=stars.usable,
        fwhm_px=stars.fwhm,
        fwhm_arcsec=stars.fwhm * scale if stars.fwhm is not None and scale else None,
        ellipticity=stars.ellipticity,
        saturation_adu=stars.saturation,
        saturated_fraction=stars.saturated_fraction,
        noise_correlation=correlation,
    )
    return conditions, stars, sub


def measure_channel(channel: Channel) -> ChannelConditions:
    """Sky, noise, stars and saturation of one mono master."""
    return _measure(channel)[0]


# --------------------------------------------------------------------------
# Channel set and the whole handoff
# --------------------------------------------------------------------------


def _channel_set_name(handoff: Handoff) -> str:
    """Canonical name of the channel set from the roles present (the super luminance alone is
    not L): "LRGB", "HaRGB", "SHO", or a line set carrying broadband, "SHO+RGB"; else the names
    joined by "+"."""
    named = [c for c in handoff.channels if c.role != "super_luminance"]
    roles = {c.role for c in named}
    lines = frozenset(
        EMISSION_LINES.get(c.name.strip().lower()) for c in named if c.role == "narrowband"
    )
    broadband = frozenset(r for r in roles if r in ("luminance", "red", "green", "blue"))
    rgb = frozenset({"red", "green", "blue"})
    lrgb = frozenset({"luminance", "red", "green", "blue"})
    broadband_name = {lrgb: "LRGB", rgb: "RGB", frozenset({"luminance"}): "L"}.get(broadband)
    if "other" not in roles:
        if not lines and broadband_name:
            return broadband_name
        if lines == {"Ha"} and broadband_name in _CARRIED_BROADBAND:
            return "Ha" + broadband_name
        if lines in _LINE_SETS and (not broadband or broadband_name in _CARRIED_BROADBAND):
            return _LINE_SETS[lines] + (f"+{broadband_name}" if broadband_name else "")
    return "+".join(sorted({c.name for c in named})) or "+".join(
        sorted(c.name for c in handoff.channels)
    )


def _sampling(fwhm_px: float | None) -> Sampling | None:
    """Undersampled below 2 px FWHM, critical up to 3.5 px, oversampled above."""
    if fwhm_px is None:
        return None
    if fwhm_px < 2.0:
        return "undersampled"
    return "critical" if fwhm_px <= 3.5 else "oversampled"


def _reference_channel(handoff: Handoff) -> Channel:
    """The channel the others are compared with: luminance, else the super luminance, else the
    largest."""
    for role in ("luminance", "super_luminance"):
        for c in handoff.channels:
            if c.role == role:
                return c
    return max(handoff.channels, key=lambda c: c.shape[0] * c.shape[1])


def _channel_notes(handoff: Handoff, measured: tuple[ChannelConditions, ...]) -> list[str]:
    """Notes on each channel: no FWHM, saturation, correlated noise, missing integration time."""
    notes = []
    for cc in measured:
        if cc.fwhm_px is None:
            notes.append(
                f"{cc.name}: no FWHM, only {cc.star_count} usable stars measured "
                f"(need {MIN_STARS})."
            )
        if cc.saturation_adu is not None:
            notes.append(
                f"{cc.name}: saturated star cores flatten near {cc.saturation_adu:.0f} ADU; "
                f"{100 * cc.saturated_fraction:.3f} % of pixels are at that level."
            )
        corr = cc.noise_correlation
        if corr is not None and corr > 1.1:
            notes.append(
                f"{cc.name}: per-pixel noise is {corr:.2f}x the neighbour-difference estimate: "
                "registration interpolation correlates neighbouring pixels, so noise is coarser "
                "than one pixel."
            )
    missing = [
        c.name
        for c in handoff.channels
        if c.role != "super_luminance" and c.integration_seconds is None
    ]
    if missing:
        notes.append(f"No integration-time metadata (OAFINTTM) for: {', '.join(missing)}.")
    return notes


def _relative_snr_notes(
    handoff: Handoff,
    reference: Channel,
    measured: dict[str, ChannelConditions],
    reference_stars: _Stars,
    reference_sub: np.ndarray,
) -> list[str]:
    """For each channel other than the reference (and the super luminance): a typical star's
    S/N relative to the reference, from the same apertures on the same stars."""
    notes = []
    xs, ys = reference_stars.xy[:, 0], reference_stars.xy[:, 1]
    aperture = reference_stars.aperture
    ref_flux, _, ref_flags = sep.sum_circle(reference_sub, xs, ys, aperture)
    ref_noise = measured[reference.name].sky_noise_adu
    for c in handoff.channels:
        if c.name == reference.name or c.role == "super_luminance":
            continue
        data = _no_data_to_nan(_read(c.path))
        cc = measured[c.name]
        work = np.ascontiguousarray(
            np.where(np.isfinite(data), data, cc.sky_level_adu), dtype=np.float32
        )
        sub = work - sep.Background(work, bw=64, bh=64, fw=3, fh=3).back()
        flux, _, flags = sep.sum_circle(sub, xs, ys, aperture)
        ok = (flags == 0) & (ref_flags == 0) & (ref_flux > 0) & (flux > 0)
        if ok.sum() >= MIN_STARS and cc.sky_noise_adu > 0:
            ratio = float(np.median(flux[ok] / ref_flux[ok])) * ref_noise / cc.sky_noise_adu
            notes.append(
                f"{c.name}: a typical star's S/N is {ratio:.2f}x its S/N in {reference.name} "
                f"({int(ok.sum())} stars, same apertures)."
            )
    return notes


def measure_conditions(handoff: Handoff) -> Conditions:
    """Measure every mono channel and summarise what the data set can show."""
    reference = _reference_channel(handoff)
    scale = reference.pixel_scale_arcsec or next(
        (c.pixel_scale_arcsec for c in handoff.channels if c.pixel_scale_arcsec), None
    )
    if not scale:
        raise ValueError("no channel has a WCS: the pixel scale is unknown")

    reference_conditions, reference_stars, reference_sub = _measure(reference)
    measured = {reference.name: reference_conditions}
    for c in handoff.channels:
        if c.name not in measured:
            measured[c.name] = measure_channel(c)
    ordered = tuple(measured[c.name] for c in handoff.channels)

    fwhm = reference_conditions.fwhm_px
    if fwhm is None:
        values = [cc.fwhm_px for cc in ordered if cc.fwhm_px is not None]
        fwhm = float(median(values)) if values else None
    notes = []
    if fwhm is not None:
        notes.append(
            f"Finest resolvable scale is about the star FWHM: {fwhm:.2f} px = "
            f"{fwhm * scale:.2f} arcsec; nothing finer is real detail."
        )
    notes += _channel_notes(handoff, ordered)
    if handoff.same_grid and len(reference_stars.xy) >= MIN_STARS:
        notes += _relative_snr_notes(handoff, reference, measured, reference_stars, reference_sub)
    elif not handoff.same_grid:
        notes.append(
            "Channels are not on one grid: relative S/N between channels was not measured."
        )

    rows, cols = reference.shape
    return Conditions(
        pixel_scale_arcsec=float(scale),
        field_deg=(cols * scale / 3600.0, rows * scale / 3600.0),
        channel_set=_channel_set_name(handoff),
        integration_hours={
            c.name: c.integration_seconds / 3600.0
            for c in handoff.channels
            if c.integration_seconds is not None and c.role != "super_luminance"
        },
        channels=ordered,
        sampling=_sampling(fwhm),
        notes=tuple(notes),
    )
