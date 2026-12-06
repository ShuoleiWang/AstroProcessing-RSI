"""sky_neutrality: the colour of the sky.

The sky is the darkest population of the sky blocks (star-masked medians in
blocks of about 21 arcsec, `_common.sky_blocks`); its colour is the median of
each channel over those blocks. All three ids are NOT_MEASURED when no sky block
is free of stars or the sky's mean level is below MIN_SKY, where a colour ratio
is noise.

Result ids:

- ``sky_neutrality`` (fraction): the largest |channel / mean(R, G, B) - 1| of
  the sky: a colour cast.
- ``sky_neutrality:tiles`` (fraction): the same in each tile of a 3 x 3 grid,
  from the tile's own darkest population; the value is the largest difference
  of a tile's channel ratio from the whole frame's: a colour gradient, or a cast
  in one panel of a mosaic. A tile whose darkest level is more than
  MAX_TILE_SKY times the frame's sky is filled by the object and is left out
  rather than read as sky (a brighter, tinted panel of a mosaic still counts).
  NOT_MEASURED when no tile has MIN_TILE_BLOCKS sky blocks.
- ``sky_neutrality:green`` (fraction): G minus the larger of R and B in the
  sky, as a fraction of the sky's mean level, from the whole frame's sky blocks
  and from each tile's; the value is the largest. No broadband sky is green: a
  cast toward cyan (O III) or yellow (unresolved stars) keeps G at or below one
  of the other two and reads at most 0. Airglow left in a stack reads green and
  is not told apart. Not for narrowband palettes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ._common import SkyBlocks, darkest_population, sky_blocks
from .base import DisplayImage, Measure, not_measured, register

MIN_BLOCKS = 16
MIN_TILE_BLOCKS = 8
MIN_TILES = 4
GRID = 3
MIN_SKY = 0.01  # below this a colour ratio is noise
MAX_TILE_SKY = 2.0  # times the frame's sky: a tile darkest at a brighter level is the object
IDS = ("sky_neutrality", "sky_neutrality:tiles", "sky_neutrality:green")


def _ratios(rgb: np.ndarray) -> np.ndarray:
    """Each channel's median over the blocks, over the mean of the three."""
    s = np.median(rgb, axis=0)
    return s / s.mean()


def _green(rgb: np.ndarray) -> float:
    """G minus the larger of R and B (medians over the blocks), over their mean."""
    s = np.median(rgb, axis=0)
    return float((s[1] - max(s[0], s[2])) / s.mean())


@dataclass
class _Tiles:
    """What the tiles of the grid measured: each measured tile's deviation from the whole
    frame's ratios, its centre and note, and its green; the skipped tiles' notes."""

    deviations: list[float] = field(default_factory=list)
    centres: list[tuple[float, float]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    greens: list[float] = field(default_factory=list)


def _measure_tiles(image: DisplayImage, sb: SkyBlocks, ratios: np.ndarray) -> _Tiles:
    """Each tile's darkest population against the whole frame's sky colour."""
    tiles = _Tiles()
    nby, nbx = sb.lum.shape
    for ri in np.array_split(np.arange(nby), GRID):
        for ci in np.array_split(np.arange(nbx), GRID):
            if len(ri) == 0 or len(ci) == 0:
                continue
            tile_rgb = sb.rgb[np.ix_(ri, ci)]
            population, level = darkest_population(sb.lum[np.ix_(ri, ci)], image.quantum)
            population &= np.all(np.isfinite(tile_rgb), axis=-1)
            if not level <= MAX_TILE_SKY * sb.level:
                tiles.skipped.append(f"(tile at {level:.3f} skipped)")
                continue
            if population.sum() < MIN_TILE_BLOCKS:
                continue
            tiles.greens.append(_green(tile_rgb[population]))
            d = _ratios(tile_rgb[population]) - ratios
            k = int(np.argmax(np.abs(d)))
            tiles.deviations.append(float(abs(d[k])))
            b = sb.block_px
            tiles.centres.append(((ri[0] + ri[-1] + 1) / 2 * b, (ci[0] + ci[-1] + 1) / 2 * b))
            tiles.notes.append(f"{'RGB'[k]}{d[k]:+.3f}@{level:.3f}")
    return tiles


@register("sky_neutrality", ids=IDS)
def measure(image: DisplayImage) -> list[Measure]:
    """The sky's colour cast, its spread over the frame, and green."""
    sb = sky_blocks(image)
    population = sb.population & np.all(np.isfinite(sb.rgb), axis=-1)
    n = int(population.sum())
    if n == 0:
        return [not_measured(i, "no star-free sky block", min_samples=MIN_BLOCKS) for i in IDS]
    rgb = sb.rgb[population]
    level = float(np.median(rgb.mean(axis=1)))
    if level < MIN_SKY:
        reason = f"sky at {level:.4f}: too dark for a colour ratio"
        return [not_measured(i, reason, n, MIN_BLOCKS) for i in IDS]
    ratios = _ratios(rgb)
    cast = float(np.max(np.abs(ratios - 1.0)))
    detail = (
        f"sky R:G:B = {ratios[0]:.3f}:{ratios[1]:.3f}:{ratios[2]:.3f} of their mean, "
        f"from {n} blocks"
    )
    cast_measure = Measure("sky_neutrality", cast, n, MIN_BLOCKS, detail, (), "fraction")
    green = _green(rgb)
    per_block = (rgb[:, 1] - np.maximum(rgb[:, 0], rgb[:, 2])) / level
    # standard error of the median: 1.2533 x sigma / sqrt(n), sigma from the MAD
    error = (
        1.2533 * 1.4826 * float(np.median(np.abs(per_block - np.median(per_block)))) / np.sqrt(n)
    )
    green_detail = f"whole sky G - max(R, B) {green:+.4f} +- {error:.4f} of the sky's level"

    tiles = _measure_tiles(image, sb, ratios)
    if not tiles.deviations:
        green_measure = Measure(
            "sky_neutrality:green",
            green,
            n,
            MIN_BLOCKS,
            green_detail + "; no tile with enough sky blocks",
            (),
            "fraction",
        )
        no_tiles = Measure(
            "sky_neutrality:tiles", None, 0, MIN_TILES, "no tile with enough sky blocks"
        )
        return [cast_measure, no_tiles, green_measure]
    green_order = np.argsort(tiles.greens)[::-1]
    green_measure = Measure(
        "sky_neutrality:green",
        max(green, tiles.greens[green_order[0]]),
        n,
        MIN_BLOCKS,
        green_detail + "; tiles: " + " ".join(f"{x:+.4f}" for x in tiles.greens),
        tuple(image.to_source(*tiles.centres[i]) for i in green_order),
        "fraction",
    )
    order = np.argsort(tiles.deviations)[::-1]
    worst = tuple(image.to_source(*tiles.centres[i]) for i in order)
    # notes[i] belongs to deviations[i]; skipped tiles are listed after the measured ones
    tiles_detail = f"largest tile deviation {tiles.notes[order[0]]}; tiles: " + " ".join(
        tiles.notes + tiles.skipped
    )
    tiles_measure = Measure(
        "sky_neutrality:tiles",
        float(tiles.deviations[order[0]]),
        len(tiles.deviations),
        MIN_TILES,
        tiles_detail,
        worst,
        "fraction",
    )
    return [cast_measure, tiles_measure, green_measure]
