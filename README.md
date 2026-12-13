# AstroProcessing-RSI

**Astrophotography post-processing as a loop: render, score, iterate. PixInsight driven unattended, every measurable defect reported, and the author's verdict as the only approval.**

![status: early alpha](https://img.shields.io/badge/status-early%20alpha-orange)
![macOS, Apple Silicon](https://img.shields.io/badge/macOS-Apple%20Silicon-111?logo=apple&logoColor=white)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab?logo=python&logoColor=white)
[![MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)

[简体中文](docs/README.zh-CN.md) · [Architecture](docs/architecture.md) · [The run](docs/run.md) · [PixInsight bridge](docs/pixinsight-bridge.md) · [Gates](docs/gates.md) · [Contributing](CONTRIBUTING.md)

> **Version 0.2 is the frame of the loop, not yet the whole loop.** `run` takes a set
> of masters to a published folder: a candidate picture, the value of every gate on it,
> a review sheet and a receipt. The candidate is still a starting point: the masters as
> they are, through one tone curve. The PixInsight stages that turn it into a picture
> worth judging are being validated on real data and are published one at a time
> ([roadmap](#roadmap)).

## Why this exists

Stacking ends with linear masters. What comes after is still an evening in PixInsight
for every target: colour calibration, gradients, deconvolution, noise, the stretch,
colour. This project automates that evening as a loop, the RSI of its name:

- **Render** a picture from the linear masters, in PixInsight, unattended.
- **Score** it: gates measure its defects and return numbers.
- **Iterate**: the next render answers what was measured.

Preprocessing has a right answer. Post-processing does not: what a good picture is depends on
the object, the channels, the optics, the seeing and what its author wants to show. So
this project keeps two things apart.

- **What can be measured is measured.** Crushed shadows, a sky that is not neutral,
  green stars, mottled noise, highlights a step clipped, coordinates that do not agree:
  each has a *gate* that returns a number. A gate can veto. It cannot approve.
- **What cannot be measured stays with the author.** No number says a picture is good.
  Only a person approves one.

Three rules hold everywhere in the code:

1. **PixInsight does the pixel work, unattended and checked.** Every session runs in a
   new PixInsight instance with every parameter set explicitly, and every file it saves
   is read back and verified before the session counts as done.
2. **Sources are read-only, outputs are create-only.** No master and no picture is
   ever overwritten.
3. **Fail closed.** A check that could not run is a failure, never a pass.

## What works today

| | What it does | Needs PixInsight |
|---|---|---|
| `astro-rsi doctor` | Says what this machine has for the PixInsight steps: the application and its modules, RC-Astro models, Gaia and MARS databases, filter curves. | installed |
| `astro-rsi preflight` | Reads the folder Ultra-Fast WBPP published, checks every master's SHA-256 against the engine's receipt (and says so when the receipt records none), measures sky, noise, stars and sampling per channel, and reports what the data can and cannot show. | no |
| `astro-rsi gates` | Measures the defects of a finished picture (any TIFF, PNG or JPEG) and judges each value against a range. | no |
| `astro-rsi run` | Takes a set of masters to a new folder: a candidate picture, the value of every gate on it, a review sheet, and a receipt with every number and every file's SHA-256. In this version the candidate is a starting point: one tone curve, no PixInsight stage yet. | no |
| `astro-rsi verify` | Checks a published folder against its receipt: the receipt is intact, and the folder holds exactly the files it records, each with the recorded size and SHA-256. | no |
| `astro_rsi.pi` (Python) | The PixInsight bridge: run a session of steps in an unattended instance, with builders for more than forty processes. | licensed |
| [`skills/`](skills/README.md) | Processing experience as rules for AI assistants: what a finished picture must be, how to get there, how to check it. | no |

## Install

macOS on Apple Silicon, Python 3.12.

```bash
git clone https://github.com/ShuoleiWang/AstroProcessing-RSI.git
cd AstroProcessing-RSI
make bootstrap
make test
```

`make bootstrap` creates `.venv` and installs the package into it; the commands below
are `.venv/bin/astro-rsi`. The tests need neither PixInsight nor a network and
take about two minutes.

### Configure (for `doctor` and the bridge)

`preflight` and `gates` need no configuration, and neither does `run` in this version.
The PixInsight steps need to know where things are on this machine:

```bash
mkdir -p ~/.config/astro-rsi
cp config.example.json ~/.config/astro-rsi/config.json
```

Edit the copy: the PixInsight application, the RC-Astro folder, the Gaia DR3, Gaia
DR3/SP and MARS database files, and the names of your filter curves, sensor curve and
white reference as PixInsight lists them. `ASTRO_RSI_CONFIG` points to a file
elsewhere.

You bring your own licences: PixInsight, and RC-Astro's BlurXTerminator,
NoiseXTerminator and StarXTerminator for the steps that use them. This project ships
none of their code. The RC-Astro settings file, which holds licence material, is only
copied and compared byte for byte; it is never parsed, logged or printed.

## Quick start

### 1. Is this machine ready?

```bash
.venv/bin/astro-rsi doctor
```

```text
PixInsight: PixInsight.app version 1.9.5 (1.9.5 Lockhart)
modules: FITS yes, PixelMath yes, IntensityTransformations yes, ColorSpaces yes, ColorCalibration yes, ImageCalibration yes, Gaia yes, GradientCorrection yes, MultiscaleProcessing yes, MaskGeneration yes, Convolution yes, BackgroundModelization yes, NoiseReduction yes, ColorManagement yes, ArcsinhStretch yes, LocalHistogramEqualization yes, Deconvolution yes, TGV yes, Geometry yes, TIFF yes, RCAstroSuite yes
optional modules: GeneralizedHyperbolicStretch yes, DeepSNR yes
RC-Astro models: BlurXTerminator BlurXTerminator.4.mlpackage/BlurXTerminator.5.mlpackage, NoiseXTerminator NoiseXTerminator.3.1.mlpackage, StarXTerminator StarXTerminator.11.mlpackage
RC-Astro settings file: present
databases: Gaia DR3 16/16, Gaia DR3/SP 20/20, MARS 2/2
curves: 'Astronomik UV-IR Block L-2' yes, 'Astronomik Deep Sky R' yes, 'Astronomik Deep Sky G' yes, 'Astronomik Deep Sky B' yes, 'Sony IMX411/455/461/533/571' yes, 'Average Spiral Galaxy' yes
builders not proven on PixInsight 1.9.5: none
doctor: OK (0 problems)
```

A missing item is listed as a problem and the command exits 1.

### 2. What can these masters show?

Point `preflight` at the folder Ultra-Fast WBPP published:

```bash
.venv/bin/astro-rsi preflight ~/astro/my-target/output
```

On the small synthetic masters the tests build (shortened):

```text
# Preflight

Target: Example Field; channel set LRGB; single field.
Masters: not verified (the engine's receipt records no hashes for them).
Observation dates (exposure-weighted mean of the integrated frames, ...): B MJD 61347.50 (3 frames); ...

| channel | role | hours | frames | sky ADU | noise ADU | stars | FWHM px | FWHM arcsec | ellipticity | saturation ADU | saturated % |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B | blue | 1.92 | 23 | 299.90 | 7.548 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |
| G | green | 1.83 | 22 | 299.92 | 6.052 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |
| L | luminance | 1.67 | 20 | 299.95 | 4.993 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |
| R | red | 1.75 | 21 | 299.90 | 6.587 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |

Pixel scale 1.0000 arcsec/px; field 0.213 x 0.142 deg (12.8 x 8.5 arcmin).
Sampling: critical (FWHM 3.08 px). Finest scale the data can show is about 3.08 arcsec; structure below that is noise or artefact.
WCS for PixInsight (B, G, L, R; CD signs -+++, SIP): no row reversal needed; TAN-only fit, largest difference from the full solution 1.432 arcsec on a 9x9 grid.
Empty pixels (NaN or zero): B 0.00 %, G 0.00 %, L 0.00 %, R 0.00 %; coverage maps for: B, G, L, R.
Grid: every channel has the same shape and WCS.

Limits of the data:
- Finest resolvable scale is about the star FWHM: 3.08 px = 3.08 arcsec; nothing finer is real detail.
- B: a typical star's S/N is 0.99x its S/N in L (130 stars, same apertures).
...

## Warnings

- none

preflight done: 0 warning(s)
```

Masters from another tool have no receipt to verify against; `--loose-masters` reads
them anyway and says so. Each file is named by its FILTER keyword; for files without
one, give `--channel FILE=TOKEN` for every file to read (only those are then read).

### 3. Does this picture have defects?

```bash
.venv/bin/astro-rsi gates my-picture.tif --pixel-scale 0.65
```

One row per measured value (shortened; a synthetic picture with a slightly green sky):

```text
| gate | verdict | value | allowed | samples | detail |
|---|---|---|---|---|---|
| sky_level | NO_RANGE | 0.1018 |  | 2757 | mode of the darkest population (2757 of 3467 star-masked 32 px blocks); ... |
| black_clip | NO_VETO | 0 | - .. 0 | 3840000 | 0 of 3840000 pixels with data have a channel at or below 1/65535 in a group ... |
| black_clip:p0.1 | NO_VETO | 0.09253 | 0.01 .. - | 3840000 | luminance of the darkest 0.1 % of pixels with data |
| white_clip | NO_VETO | 0 | - .. 0 | 3840000 | no pixel with data at 1.0 in all channels |
| sky_neutrality | NO_RANGE | 0.02976 |  | 2757 | sky R:G:B = 0.990:1.030:0.980 of their mean, from 2757 blocks |
| green_stars | NO_RANGE | 0 |  | 394 | 0 of 394 star peaks with G > 1.06 x mean(R, B); median G/mean(R,B) 1.000 |
... (23 rows in all)
gates: 0 veto(es) of 3 judged, 20 measured without a range, 0 not measured; no veto is not approval
```

Three ranges hold for every picture and are always judged: no crushed shadow, a floor
that is not hiding clipping, nothing but star cores burnt to white. Everything else
depends on the subject, so the other values are reported without a verdict until you
say what you accept:

```json
{
  "sky_level": { "low": 0.06, "high": 0.14, "unit": "display" },
  "sky_neutrality": { "high": 0.02 }
}
```

```bash
.venv/bin/astro-rsi gates my-picture.tif --pixel-scale 0.65 --ranges my-ranges.json
```

```text
| sky_neutrality | VETO | 0.02976 | - .. 0.02 | 2757 | sky R:G:B = 0.990:1.030:0.980 of their mean, from 2757 blocks |
...
gates: 1 veto(es) of 5 judged, 18 measured without a range, 0 not measured (sky_neutrality)
```

The command exits 0 when every value that has a range was measured and lies inside
it, 2 with a veto, and 3 when nothing was vetoed but such a value could not be
measured, so it can guard a script. No veto is not approval.
[docs/gates.md](docs/gates.md) describes every gate.

### 4. A first candidate from the masters

```bash
.venv/bin/astro-rsi run ~/astro/my-target/output --output ~/astro/my-target/candidate-1
```

On the same synthetic masters (shortened):

```text
masters: 4 channel(s) measured (LRGB)
candidate: R, G, B through one tone curve
| gate | verdict | value | allowed | samples | detail |
|---|---|---|---|---|---|
| sky_level | NO_RANGE | 0.1001 |  | 553 | mode of the darkest population (553 of 647 star-masked 21 px blocks); ... |
| black_clip | NO_VETO | 0 | - .. 0 | 393216 | 0 of 393216 pixels with data have a channel at or below 1/65535 in a group ... |
... (23 rows in all)
run published candidate-1 (sha256:ee08b4d33d1a): gates: 0 veto(es) of 3 judged, 15 measured without a range, 5 not measured; no veto is not approval
```

The new folder holds:

| File | What it is |
|---|---|
| `candidate.tif` | A 16-bit TIFF of the red, green and blue masters (without all three: the luminance master, or the only master), each from its own sky through one tone curve. The sky is neutral at 0.10 and no sky noise is clipped. Nothing is calibrated, sharpened or denoised yet: it shows what the masters hold. |
| `review.md` | What the masters are (the preflight report), how the candidate was formed, and the gate table. |
| `receipt.json` | Every number of the run and the SHA-256 of every master and every file written, in a canonical form whose id is its own hash. |
| `valid.npy` | Only when some pixels hold no data (a mosaic's border): where the data are. Those pixels are left out of the gates. |

The folder appears whole or not at all. The run writes into
`candidate-1.astro-rsi-staging` beside it and renames that into place last; a run that
fails removes it and publishes nothing; an existing folder is refused, never written
into. `--ranges` judges the candidate against your ranges as in `gates`, with the same
exit codes: a candidate with a veto is still published, with the veto on record.
`--loose-masters` and `--channel` work as in `preflight`.
[docs/run.md](docs/run.md) describes the stages and the receipt.

Later, `astro-rsi verify ~/astro/my-target/candidate-1` says whether the folder is
still as its receipt records.

### 5. Drive PixInsight from Python

```python
from pathlib import Path

from astro_rsi.contracts import PiSession
from astro_rsi.pi import load_config, run_session, steps

invert = steps.pixel_math(
    "invert",
    "picture",
    expression="1 - $T",
    symbols="",
    rescale=False,
    truncate=True,
    use_64bit=False,
    new_image=None,
    mask=None,
)
session = PiSession(
    opens={"picture": Path("/abs/path/picture.fits")},
    steps=(invert,),
    saves={"picture": Path("/abs/path/inverted.fits")},  # must not exist yet
)
result = run_session(session, Path("/abs/path/work"), load_config())
print(result.status, result.conclusion)
```

[examples/pixinsight_session.py](examples/pixinsight_session.py) is the same thing as a
runnable script that also checks the result. What a session guarantees:

- It runs in **its own new instance** (`-n --automation-mode`) and never touches a
  PixInsight you have open. It does not even start beside one: it waits up to ten
  minutes for it to exit and refuses if it does not, because the RC-Astro settings
  file is shared.
- **Every parameter is explicit.** A builder sets all of a process's parameters, so the
  result never depends on what PixInsight remembers from its last use.
- **Every saved file is read back** and compared with what PixInsight reported before
  the session is `OK`. A save that did not finish is never mistaken for a result.
- **The RC-Astro settings file is byte-identical afterwards.** If the run is killed,
  the next session puts the file back before it launches PixInsight. Only a change
  made while another PixInsight was running is left as found.
- One conclusion line is printed on every exit path, and a timeout or an interrupt
  ends PixInsight with everything it started.

[docs/pixinsight-bridge.md](docs/pixinsight-bridge.md) has the details, including the
PixInsight behaviours a caller must know (results clipped to [0, 1] without notice; a
WCS read mirrored).

## Skills for AI assistants

[`skills/`](skills/README.md) holds processing experience as rules an AI assistant can
follow: the default chain, stars, sky and background, fidelity to the data, the review
before delivery, and PixInsight automation. Each rule says what goes wrong without it
and how to check it. The rules come from pictures their author accepted and from juried
reviews of those pictures.

An assistant that reads project skills finds them when it is opened in this repository;
any other assistant starts from [`AGENTS.md`](AGENTS.md). The skills also work outside
this repository: copy a skill folder into your assistant's skills folder.

## How it fits together

```mermaid
flowchart LR
    subgraph data [Masters]
        E["Ultra-Fast WBPP output<br/>masters + receipt"] --> H["handoff<br/>verify every hash"]
        H --> C["conditions<br/>sky, noise, stars, sampling"]
        C --> P["preflight report"]
    end
    subgraph bridge [PixInsight bridge]
        S["PiSession<br/>opens, steps, saves"] --> R["one script"]
        R --> X[("PixInsight<br/>new unattended instance")]
        X --> V["saved files,<br/>read back and verified"]
    end
    subgraph picture [Picture]
        I["TIFF / PNG / JPEG"] --> G["gates"]
        G --> T["values and vetoes"]
    end
    C -->|run| K["candidate.tif<br/>one tone curve"]
    K --> G
    T -->|run| O["published folder<br/>candidate, review, receipt"]
```

| Module | Role |
|---|---|
| `contracts.py` | The types the modules exchange. |
| `handoff.py` | Reads the engine's published folder and verifies the masters. |
| `conditions.py` | Measures the masters: sky, noise, stars, FWHM, saturation, sampling. |
| `preflight.py` | The report: what the data can show, and warnings. |
| `pixels.py` | Prepares images for PixInsight: unit mapping, the WCS it reads correctly, create-only files. |
| `pi/` | The PixInsight bridge. |
| `gates/` | The defect gates and their ranges. |
| `run.py` | The run: masters to a published folder. |
| `stretch.py` | The tone curve of the starting-point candidate. |
| `receipt.py` | The receipt's canonical form and its id. |
| `cli.py` | The command line. |

[docs/architecture.md](docs/architecture.md) explains the boundaries between them.

## Roadmap

Published when validated on real data, in this order:

1. **The linear stage of `run`**: PixInsight sessions in front of the tone curve
   (plate-solve check, spectrophotometric colour calibration, gradient correction,
   deconvolution, noise reduction), each recorded in the receipt.
2. **The display render**: one measurement-driven render for every kind of field,
   with the author's choices on a small card.
3. **More gates**: bright-star halos and rings, mosaic seams, sharpness steps,
   comparison with a picture the author accepted.
4. **Standards**: ranges taken from pictures their authors approved, per kind of
   object, channel set and sampling.

## Development

```bash
make test    # the test suite
make check   # ruff lint and format check, public-tree check
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the ground rules and how to add a gate or a
step builder, and [CHANGELOG.md](CHANGELOG.md) for what changed.

## Relationship to other software

This is an independent project. It contains no PixInsight or RC-Astro code and is not
affiliated with or endorsed by Pleiades Astrophoto or RC-Astro; PixInsight,
BlurXTerminator, NoiseXTerminator and StarXTerminator are their owners' products and
need their own licences. It reads the folder
[Ultra-Fast WBPP](https://github.com/ShuoleiWang/Ultra-Fast-WBPP) publishes (masters
with a receipt to verify them against) and loose linear masters from any other
stacker.

## Licence

[MIT](LICENSE).
