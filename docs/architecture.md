# Architecture

Version 0.2 holds three paths that do not depend on each other, the types they share,
and the run, which joins two of them. This page says what each module is responsible
for, what it may know about, and the conventions that hold across them.

## The paths

```
masters ──► handoff ──► conditions ──► preflight ──► report
session ──► pi.script ──► PixInsight ──► pi.readback ──► verified files
picture ──► gates.base ──► gates.* ──► verdicts

run:  masters ──► conditions ──► candidate ──► gates ──► review + receipt ──► published folder
```

1. **Masters to report.** `handoff` reads the folder the engine published into a
   `Handoff` and verifies each master's SHA-256 against the engine's receipt.
   `conditions` measures every channel. `preflight` writes what the data can and
   cannot show.
2. **Session to verified files.** A `PiSession` names the files to open, the steps to
   run and the files to save. `pi.script` renders it into one JavaScript file,
   `pi.runner` runs that in a new PixInsight instance, and `pi.readback` reads every
   saved file back.
3. **Picture to verdicts.** `gates` reads a finished picture as a display image, runs
   every gate, and judges each value against a range.
4. **The run.** `run` measures the masters, forms a candidate picture from them,
   measures the candidate with the gates, records everything in a review sheet and a
   receipt, and publishes the folder ([run.md](run.md)). The candidate of this
   version is formed without PixInsight; the linear stage will put sessions of the
   second path between the conditions and the candidate.

## Modules

| Module | Responsible for | Knows nothing about |
|---|---|---|
| `contracts.py` | The frozen dataclasses the modules exchange: `Handoff`, `Channel`, `Conditions`, `ChannelConditions`, `Range`, `GateResult`, `PiStep`, `PiSession`, `PiStepResult`, `PiSessionResult`. | Everything else. |
| `handoff.py` | Reading the engine's folder (or loose masters): roles, WCS, coverage maps, hash verification. | PixInsight, gates. |
| `conditions.py` | Measuring the masters: sky level and noise, stars, FWHM, ellipticity, saturation, sampling, the channel set's name. | PixInsight, gates. |
| `preflight.py` | Turning a handoff and its conditions into a report with warnings (it asks `pixels` what PixInsight will read of each WCS). | Gates, the bridge. |
| `pixels.py` | What an image needs before PixInsight opens it and after it saves it: the unit map, the TAN header, create-only FITS and TIFF files. | Processes, gates. |
| `pi/config.py` | Where things are on this machine. | Masters, gates. |
| `pi/doctor.py` | What the machine has: the application's version, its modules, the configured files and the curve names in PixInsight's libraries. It never launches PixInsight. | |
| `pi/steps.py` | The step builders: each returns a `PiStep` for one PixInsight process with every parameter set. | How steps are run. |
| `pi/script.py`, `pi/runtime.js` | Rendering a session into one script, and the JavaScript that runs it inside PixInsight. | |
| `pi/runner.py` | The life of a session: what is refused before launch, the launch, the timeout, interrupts, the conclusion line. | What the steps mean. |
| `pi/isolation.py` | Keeping a session alone: the session lock, waiting for other PixInsight instances, the process group and its end, the record of the running instance. | |
| `pi/readback.py` | Reading the outcome back: the result record, the step results, and every saved file against what PixInsight recorded for it. | |
| `pi/rcastro.py` | Keeping the RC-Astro settings file byte-identical across a session. | |
| `pi/export.py` | A step that writes a view as a 16-bit TIFF, and the check of that file. | |
| `pi/process.py`, `pi/paths.py` | Whether a recorded process still runs; reducing paths in text to file names. | |
| `gates/base.py` | Reading pictures as display images, the gate registry, judging. | Masters, PixInsight. |
| `gates/_common.py` | What several gates share: the star list, the sky mask, the sky blocks, strip-wise filters. | |
| `gates/<name>.py` | One defect each. | Each other. |
| `gates/ranges.py` | The universal ranges and an author's ranges file. | |
| `run.py` | The run's stages in order, its staging folder and the exclusive rename that publishes it. | PixInsight (in this version). |
| `stretch.py` | The tone curve of the starting-point candidate: each plane from its own sky, one curve for all. | Files, gates. |
| `receipt.py` | The receipt's canonical form, its id, the SHA-256 of a file, and the check of a published folder against its receipt. | What a receipt records. |
| `cli.py` | The command line: parse, call, print one conclusion line, set the exit code. | |

Modules exchange the types in `contracts.py`, and the three paths do not import each
other, with small exceptions: `preflight` uses `pixels` to say what PixInsight will
read of a WCS, `handoff` takes the SHA-256 of a file from `receipt`, and the command
line uses `pi/paths.py` to keep folders out of its conclusion lines. `run` is the one
module that calls across the paths: it measures conditions, puts the preflight report
into the review sheet, writes the candidate through `pixels` and runs the gates.

## Conventions

**Pixel values.** Masters are linear, in the engine's units (ADU), float32, with NaN
where there are no data; they are never rewritten. PixInsight works in [0, 1], so an
image is mapped onto that range by one affine `UnitMap` for all channels of a set
before PixInsight opens it, and mapped back afterwards. When no pixel is negative the
map's zero stays at zero, so flux ratios are exact. A finished picture is a *display
image*: float32 RGB in [0, 1], whatever the file's bit depth.

**Coordinates.** Positions are (row, column) with row 0 the first row of the file.
Gates report the worst places in pixels of the file they read, also when they
measured on a block-averaged copy.

**Lengths.** A gate's lengths that describe the sky (a sky block, the reach of a star
mask, a clipped core) are defined at a reference sampling of 0.648 arcsec per pixel
and converted to the picture's own sampling. That is why `gates` asks for
`--pixel-scale`: the same patch of sky is a different number of pixels in a different
picture. Lengths tied to the pixel grid, such as the windows that measure pixel
noise, stay in pixels.

**Text.** Every command and every PixInsight session prints exactly one conclusion
line, last, on every exit path, including failures and interrupts. Conclusion lines
name files, never the folders they are in.

## How the three rules are kept

**Sources are read-only.** `handoff` and `conditions` open the masters for reading
only. A handoff whose receipt says the engine did not publish verified masters is
refused; a master whose hash differs from the receipt is refused with the file's
name.

**Outputs are create-only.** `pixels` writes every file under a temporary name in
the target folder and links it into place, which fails if the name appeared in the
meantime (on a file system without hard links it checks, then renames). The runner
refuses a session whose work folder already holds a script, a result or a log, and
one whose save target exists. The one existing file the bridge ever replaces is the
RC-Astro settings file, when it puts it back as it was. `run` refuses an output folder
that exists, writes into a staging folder beside it and publishes with a rename that
fails if the name was taken during the run.

**Fail closed.** A session is `OK` only when every step reported success and every
saved file, read back, has the shape, the count of finite samples and the channel
medians PixInsight recorded for it. A gate that cannot measure returns
`NOT_MEASURED` with the reason; a gate that raises is reported the same way, never
skipped; and the `gates` command does not exit 0 when a value that has a range could
not be measured. A value with no range is `NO_RANGE`, which is not a pass either: it
is a number waiting for someone to say what they accept. A run that fails removes its
staging folder and publishes nothing; a candidate with a veto is published with the
veto in its receipt, and the exit code says so.

## Testing

The tests build their own data: synthetic masters with a receipt
(`tests/synth_masters.py`), synthetic display pictures (`tests/synth_display.py`),
and a stand-in for the PixInsight executable (a shell script written by
`tests/test_pi_runner.py`) that leaves the result record and the files a real instance
would. The JavaScript that runs inside PixInsight is exercised under Node when it is
installed. The tests need neither PixInsight nor a network.

What only a real PixInsight can show is recorded where it was shown:
`pi/verified.json` lists, for each process a builder wraps, the PixInsight version
it ran on and what was measured of its result (or that it ran and nothing was
measured).
