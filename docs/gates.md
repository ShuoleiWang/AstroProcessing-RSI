# Gates

A gate measures one kind of defect on a finished picture and returns numbers. It
never looks at how the picture was made and never says a picture is good.

```bash
astro-rsi gates my-picture.tif --pixel-scale 0.65 [--ranges my-ranges.json] [--valid mask.fits]
```

- The picture is a TIFF (8- or 16-bit integer, or float), an 8- or 16-bit PNG, or a
  JPEG. It is read as RGB in [0, 1]; values outside that range are clipped. A TIFF
  stored in strips and a non-interlaced PNG are read a strip at a time; a tiled or
  planar TIFF, a palette or interlaced PNG and a JPEG are decoded whole.
- `--pixel-scale` is the picture's sampling in arcsec per pixel. Lengths that
  describe the sky (a sky block, the reach of a star mask, a clipped core) are
  defined at 0.648 arcsec per pixel and converted, so the same patch of sky is
  measured in any picture. Lengths tied to the pixel grid (the noise windows of
  `texture`, the ring around a star image) are in pixels of the picture.
- `--valid` is a mask on the picture's grid (FITS, `.npy` or TIFF, non-zero where
  there are data). Pixels without data, such as the empty border of a mosaic, are
  never counted as sky, stars or clipping. Only `empty_frame` ignores the mask: it
  counts what a viewer sees.

## Reading the result

One row per measured value; the `gate` column holds the result id:

| verdict | meaning |
|---|---|
| `VETO` | The value lies outside its range. |
| `NO_VETO` | The value lies inside its range. This is not approval. |
| `NO_RANGE` | Measured, but no range was given for it. |
| `NOT_MEASURED` | The gate could not measure: too few stars or sky blocks, non-finite pixels, or an error inside the gate. The `detail` column says why. Never a pass. |

`samples` is the number of stars, tiles or pixels the value rests on. From Python,
each result also carries `worst`: the (row, column) places in the file where the
defect is strongest.

| exit code | meaning |
|---|---|
| 0 | Every value that has a range was measured and lies inside it. |
| 2 | At least one veto. |
| 3 | No veto, but a value that has a range could not be measured. |
| 1 | The command failed. |
| 64 | The command line was refused. |

## Ranges

Three ranges hold for every picture and are always judged:

| result id | range | why |
|---|---|---|
| `black_clip` | at most 0 | No connected area crushed to the bottom of the display range. |
| `black_clip:p0.1` | at least 0.01 | The darkest 0.1 % of the pixels stays above the floor: a soft floor must not hide clipping. |
| `white_clip` | at most 0 | Nothing but star cores burnt to white. |

Every other value depends on the subject. A dark-sky galaxy field and the core of a
bright nebula do not have the same sky level, and an author may want either. Those
values are reported as `NO_RANGE` until a ranges file says what the author accepts:

```json
{
  "sky_level": { "low": 0.06, "high": 0.14, "unit": "display" },
  "sky_neutrality": { "high": 0.03 },
  "green_stars": { "high": 0.05, "unit": "fraction" }
}
```

Keys are result ids from the tables below. `low` and `high` are inclusive bounds;
give one or both. `unit` is a label for the reader. A range given for one of the
three universal ids replaces it. An unknown result id or key is an error, not
ignored.

## The gates

Gates run in this order. Display levels are luminance in [0, 1].

### `sky_level`: how bright the sky is

| result id | unit | measures |
|---|---|---|
| `sky_level` | display level | The level of the darkest large group of star-masked sky blocks (about 21 arcsec each). A galaxy that fills the frame does not lift it. |
| `sky_level:dark_gap` | ratio | The 5th over the 50th percentile of the star- and object-free background on a 4 arcsec grid: how dark the gaps in faint extended light are. |
| `sky_level:dark_patch` | sky noise | Mean depth of the deepest patch of at least 0.9 arcmin² that is darker than the blocks within 5.5 arcmin. A dark blotch. |
| `sky_level:dark_patch@edge` | sky texture | The same patches where they touch the frame's edge or an area without data, in units of the frame's own sky texture; 0 when there is none. An over-corrected border. |

### `black_clip`: crushed shadows

| result id | unit | measures |
|---|---|---|
| `black_clip` | fraction | Share of pixels with data that sit at the bottom of the display range in a channel, in connected groups of at least 25 px (at the reference scale). |
| `black_clip:isolated` | pixels | Floor pixels outside such groups: single hot or cold outliers. Reported, not a defect by itself. |
| `black_clip:p0.1` | display level | Luminance of the darkest 0.1 % of the pixels with data. |

### `white_clip`: burnt highlights

| result id | unit | measures |
|---|---|---|
| `white_clip` | fraction | Share of pixels at 1.0 in all three channels outside compact star cores (radius up to 40 px at the reference scale). |

### `empty_frame`: an empty border

| result id | unit | measures |
|---|---|---|
| `empty_frame` | fraction | Share of pixels at the floor in every channel in regions that touch the edge: a border that was not cropped. |

### `sky_neutrality`: the colour of the sky

| result id | unit | measures |
|---|---|---|
| `sky_neutrality` | fraction | Largest departure of a channel from the mean of the three in the sky: a colour cast. |
| `sky_neutrality:tiles` | fraction | Largest difference between the sky colour of one tile of a 3 × 3 grid and that of the whole frame: a colour gradient, or one panel's cast. |
| `sky_neutrality:green` | fraction | Green minus the larger of red and blue in the sky, over the sky's level; the largest of the whole frame and the tiles. A green sky. |

### `sky_mottle`: blotchy noise

| result id | unit | measures |
|---|---|---|
| `sky_mottle:0.65-1.3`, `:1.3-2.6`, `:2.6-5.2`, `:5.2-10.4`, `:10.4-21` | percent of sky | Rms of the sky's structure between the two Gaussian sigmas of the band (in arcsec), as the median over the fainter 60 % of the clean 120 arcsec tiles. Noise reduction that leaves mottle raises the coarse bands against the fine ones. |

### `star_saturation`: the colour of the stars

| result id | unit | measures |
|---|---|---|
| `star_saturation:0.08-0.20`, `:0.20-0.45`, `:0.45-0.80`, `:0.80-` | 0 to 1 | Median colour saturation, (max − min) / max of the background-subtracted R, G and B light, of the star-like sources in each class of display peak. Grey stars, or over-coloured ones. |

### `green_stars`: green star cores

| result id | unit | measures |
|---|---|---|
| `green_stars` | fraction | Share of star cores whose green exceeds 1.06 × the mean of red and blue, with the light taken above the local background. |

### `texture`: pasted or over-smoothed areas

| result id | unit | measures |
|---|---|---|
| `texture:flat_patch` | source pixels | Area of the largest smooth patch whose noise steps up at least 5 × across its boundary. Pixel noise is part of a picture; an area without it was painted or smoothed. |

## What gates do not do

- They do not rank pictures and they do not approve one. A picture with no veto can
  be dull, and a striking one can carry a veto its author accepts.
- They do not know the subject. A range that suits one field is wrong for another,
  which is why only three ranges are universal.
- They measure the picture they are given. Whether it is faithful to the data is a
  comparison with the linear masters, which this version does not make.

## Using the gates from Python

```python
from astro_rsi.gates import UNIVERSAL_RANGES, load_display, run_gates

image = load_display("my-picture.tif", pixel_scale_arcsec=0.65)
for result in run_gates(image, UNIVERSAL_RANGES):
    print(result.gate, result.verdict, result.value, result.detail)
```

[CONTRIBUTING.md](../CONTRIBUTING.md) says how to add a gate.
