"""sky_mottle: blotches in the sky, by size.

For each band of BANDS, the luminance is filtered with a difference of
Gaussians (the two sigmas, in arcsec, bound the band) and its standard
deviation is taken over the star-free pixels of square tiles of TILE_ARCSEC.
Only tiles that hold data in at least MIN_VALID of their area and are clean
enough of stars for the band are used, and of those the fainter 60 % (by sky
level). The value is the median of the tiles' deviations as a percentage of
the median sky level of those tiles.

A tile is clean for the two finest bands when at least 50 % of it is free of
stars, for the coarser ones at 75 %: each band is filtered with the stars in,
so a coarse band picks up star light that leaks past the mask, while the fine
bands are barely touched; a star-rich field then keeps its fine bands instead
of losing all of them.

Result ids ``sky_mottle:<low>-<high>`` (percent of the sky level), one per
band: 0.65-1.3, 1.3-2.6, 2.6-5.2, 5.2-10.4 and 10.4-21 arcsec. A band is
NOT_MEASURED when the image is smaller than one tile, when its finer sigma is
below half a pixel of the image, or when fewer than MIN_TILES tiles qualify.
The worst places are the centres of the tiles with the highest deviation
relative to their own sky.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage as nd

from ._common import (
    STRIP_ROWS,
    dilate,
    filled_luminance,
    gauss_halo,
    par_filter,
    run_strips,
    strips,
)
from .base import DisplayImage, Measure, not_measured, register

BANDS = ((0.65, 1.3), (1.3, 2.6), (2.6, 5.2), (5.2, 10.4), (10.4, 21.0))  # arcsec sigma
IDS = tuple(f"sky_mottle:{a:g}-{b:g}" for a, b in BANDS)
MIN_TILES = 8
TILE_ARCSEC = 120.0
CLEAN = (0.5, 0.5, 0.75, 0.75, 0.75)  # star-free share a tile needs, per band
MIN_VALID = 0.95  # share of a tile that must hold data
FAINT_SHARE = 60  # percent: the tiles of the faintest sky that are used


def _star_mask(y: np.ndarray, image: DisplayImage) -> np.ndarray:
    """Pixels more than 4 noises above a 60 px median background, grown by 6 px, and pixels
    above 0.5, grown by 25 px (at REFERENCE_SCALE); one noise for the whole frame."""
    small = y[::4, ::4]
    bg = par_filter(nd.median_filter, np.ascontiguousarray(small), 7, size=15)
    bg = nd.zoom(bg, 4, order=1)[: y.shape[0], : y.shape[1]]
    if bg.shape != y.shape:
        bg = np.pad(bg, ((0, y.shape[0] - bg.shape[0]), (0, y.shape[1] - bg.shape[1])), mode="edge")
    # noise of the pixels with data only: filled no-data pixels sit exactly on the
    # background and would shrink it until every pixel reads as a star
    rs = (y[::3, ::3] - bg[::3, ::3])[image.valid_mask[::3, ::3]]
    mad = float(np.median(np.abs(rs))) * 1.4826 if rs.size else 0.0
    it_star, it_bright = max(1, int(round(image.px(6)))), max(1, int(round(image.px(25))))
    halo = max(it_star, it_bright)
    h = y.shape[0]
    star = np.empty(y.shape, bool)

    def one(r0: int, r1: int) -> None:
        s0, s1 = max(0, r0 - halo), min(h, r1 + halo)
        st = dilate(y[s0:s1] - bg[s0:s1] > 4 * max(mad, 1e-6), it_star)
        st |= dilate(y[s0:s1] > 0.5, it_bright)
        star[r0:r1] = st[r0 - s0 : r1 - s0]

    # small strips: THREADS strips with their halos in memory at once
    run_strips(one, strips(h, 1, max(STRIP_ROWS // 2, 2 * halo)))
    return star


def _band_stds(
    y: np.ndarray, star: np.ndarray, tiles: list[tuple[int, int]], t: int, sa: float, sb: float
) -> dict:
    """Std of the difference of Gaussians (sigma sa, sb px) over each tile's star-free
    pixels, the band computed in strips of tile rows with a halo of the wider kernel."""
    halo = gauss_halo(max(sa, sb))
    h = y.shape[0]
    rows = sorted({r0 for r0, _ in tiles})
    per = max(1, STRIP_ROWS // t)
    groups = [rows[i : i + per] for i in range(0, len(rows), per)]

    def one(g: list[int]) -> dict:
        r_lo, r_hi = g[0], g[-1] + t
        s0, s1 = max(0, r_lo - halo), min(h, r_hi + halo)
        crop = y[s0:s1]
        band = nd.gaussian_filter(crop, sa) - nd.gaussian_filter(crop, sb)
        out = {}
        for r0, c0 in tiles:
            if r0 in g:
                m = ~star[r0 : r0 + t, c0 : c0 + t]
                out[(r0, c0)] = float(np.std(band[r0 - s0 : r0 - s0 + t, c0 : c0 + t][m]))
        return out

    res: dict = {}
    for part in run_strips(lambda a, b: one(groups[a]), [(i, i + 1) for i in range(len(groups))]):
        res.update(part)
    return res


Tile = tuple[int, int, float, float]  # first row, first column, sky level, star-free share


def _tiles(image: DisplayImage, y: np.ndarray, star: np.ndarray, t: int) -> list[Tile]:
    """The tiles of side ``t`` that hold enough data and are clean enough for the finest
    bands."""
    valid = image.valid_mask
    tiles = []
    for r0 in range(0, y.shape[0] - t + 1, t):
        for c0 in range(0, y.shape[1] - t + 1, t):
            free = ~star[r0 : r0 + t, c0 : c0 + t]
            share = float(free.mean())
            if share >= min(CLEAN) and float(valid[r0 : r0 + t, c0 : c0 + t].mean()) >= MIN_VALID:
                tiles.append((r0, c0, float(np.median(y[r0 : r0 + t, c0 : c0 + t][free])), share))
    return tiles


def _band(
    image: DisplayImage,
    y: np.ndarray,
    star: np.ndarray,
    tiles: list[Tile],
    t: int,
    result_id: str,
    band: tuple[float, float],
    clean: float,
) -> Measure:
    """One band's measure over the faint tiles at least ``clean`` free of stars."""
    low, high = band
    ps = image.pixel_scale_arcsec
    use = [tile for tile in tiles if tile[3] >= clean]
    if not use:
        return Measure(result_id, None, 0, MIN_TILES, f"no tile is {clean:.0%} star-free")
    sky = np.array([tile[2] for tile in use])
    faint = sky <= np.percentile(sky, FAINT_SHARE)
    if low / ps < 0.5:
        return not_measured(
            result_id,
            f"band {low:g}-{high:g} arcsec is finer than half a pixel at {ps:.2f} arcsec/px",
            int(faint.sum()),
            MIN_TILES,
        )
    corners = [(tile[0], tile[1]) for tile, keep in zip(use, faint, strict=True) if keep]
    band_std = _band_stds(y, star, corners, t, low / ps, high / ps)
    stds, relative, where = [], [], []
    for (r0, c0, level, _), keep in zip(use, faint, strict=True):
        if not keep:
            continue
        sd = band_std[(r0, c0)]
        stds.append(sd)
        relative.append(sd / level if level > 0 else np.inf)
        where.append((r0 + t / 2, c0 + t / 2))
    faint_sky = float(np.median(sky[faint]))
    if faint_sky <= 0:
        return Measure(result_id, None, len(stds), MIN_TILES, "sky of the faint tiles is 0")
    order = np.argsort(relative)[::-1][:8]
    worst = tuple(image.to_source(*where[i]) for i in order)
    value = float(np.median(stds)) / faint_sky * 100.0
    detail = (
        f"median band rms {float(np.median(stds)):.5f} over {len(stds)} faint tiles of "
        f"{len(use)} at least {clean:.0%} star-free, sky {faint_sky:.4f}"
    )
    return Measure(result_id, value, len(stds), MIN_TILES, detail, worst, "% of sky")


@register("sky_mottle", ids=IDS)
def measure(image: DisplayImage) -> list[Measure]:
    """The sky's band-limited rms in each band of BANDS."""
    y = image.luminance if image.valid is None else filled_luminance(image)
    t = int(TILE_ARCSEC / image.pixel_scale_arcsec)
    if t < 16 or y.shape[0] < t or y.shape[1] < t:
        reason = f"image smaller than one {TILE_ARCSEC:g} arcsec tile"
        return [not_measured(i, reason, min_samples=MIN_TILES) for i in IDS]
    star = _star_mask(y, image) | ~image.valid_mask
    tiles = _tiles(image, y, star, t)
    return [
        _band(image, y, star, tiles, t, result_id, band, clean)
        for result_id, band, clean in zip(IDS, BANDS, CLEAN, strict=True)
    ]
