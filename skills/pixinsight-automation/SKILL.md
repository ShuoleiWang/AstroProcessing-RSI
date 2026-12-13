---
name: pixinsight-automation
description: Drive PixInsight unattended from scripts. Covers launching a separate instance, script and data conventions, the RC-Astro tools (BlurXTerminator, NoiseXTerminator, StarXTerminator), setting up Gaia, SPFC, SPCC and MGC, and the pitfalls that give wrong results without an error. Use when writing or debugging a script that runs PixInsight processes from the command line, when a PixInsight result differs between runs, and before any process that depends on the astrometric solution.
---

# PixInsight automation

Measured on PixInsight 1.9.5 on macOS. The package `astro_rsi.pi` of this repository
implements what follows (see `docs/pixinsight-bridge.md`); `astro-rsi doctor` reports
what a machine has.

## Launch

```
PixInsight -n --automation-mode --no-splash --no-focus-stealing \
  --no-startup-scripts -r=/absolute/path/script.js --force-exit
```

- `-n` starts a new instance. Without it the command is handed to the instance the
  user has open.
- Script paths are absolute: the working directory is the launcher's.
- One instance at a time. Wait until no other scripted instance runs, confirm the
  script's first log line within a time limit, and stop only the instance you started,
  identified by its `-r=` path.
- After an instance was killed, macOS may show a "reopen windows?" dialog and the next
  launch hangs at full CPU. A clean launch and exit clears it.
- Files given on the command line are not loaded before `-r` scripts. To load process
  icons, pass a first `-r=load.scp` that contains `open "<path>.xpsm"`.

## Script

- Open with `ImageWindow.open(path)[0]`; in automation mode views are named Image01,
  Image02, so set `w.mainView.id` yourself.
- Run with `new Process` then `P.executeOn(w.mainView, false)`.
- Save with `w.saveAs(out, false, false, false, false)`, then `w.forceClose()`.
- `console.beginLog()` and `console.endLog().toString()` capture the console. It is the
  only way to see why a process failed.
- Record each process's parameters with `P.toSource()`.
- Skip outputs that already exist, so a relaunch resumes.
- `saveAs` returning true is not proof: a full disk at the end of a save was reported
  as success. Re-read the file or check its size, and never overwrite.

## Data

- Give PixInsight float FITS normalised to [0, 1] with `(x - lo) / (hi - lo)` and map
  back afterwards.
- Set areas without data to 0: GradientCorrection ignores pixels below its low clipping
  level.
- A FITS round trip keeps the row order.

## RC-Astro tools

- **Set every parameter in the script.** A new BlurXTerminator or NoiseXTerminator
  instance starts from the last-used values in RC-Astro's settings file, not from the
  defaults, and any PixInsight session changes them. An automatic PSF that had become a
  fixed 5.0 gave stars of 2.76 px instead of 2.26 px from the same input, with no error.
- Each run rewrites that settings file, so save the user's copy first and restore it
  afterwards, as opaque bytes. **Never print or log that file**: it holds licence keys
  and the account e-mail.
- With the same settings the tools reproduce earlier outputs byte for byte.
- NoiseXTerminator: `denoise` only acts with `enable_frequency_separation = false` (set
  `enable_color_separation = false` as well). With the defaults it runs at 0.15 for
  high frequencies, so a default run barely touches fine noise.
- NoiseXTerminator's strength is a linear blend, so one pass at 0.9 plus a blend with
  the input serves any strength.

## Catalogue-based calibration

- The TAN WCS of a FITS file is read as the astrometric solution.
- Configure Gaia in the session:
  `new Gaia; command = "configure"; dataRelease = Gaia.prototype.DataRelease_3_SP;
  databaseFilePaths = [...]; executeGlobal()`. The enums live on `Gaia.prototype`. Use
  `DataRelease_3` for the astrometric files.
- For a monochrome image set `grayFilterTrCurve` and `deviceQECurve` from the filter
  library.
- MultiscaleGradientCorrection with the MARS database: `useMARSDatabase = true`,
  `marsDatabaseFiles = [[true, path], ...]`. SpectrophotometricFluxCalibration must run
  first in the same session. MARS DR1 has no luminance band. A gradient scale of 1024
  held; 512 imported the reference's own bright-star halos and noise. Check that the
  database covers the field before relying on it.

## Astrometric pitfalls (1.9.5)

- A FITS file that carries only WCS keywords with `CD1_2 <= 0` gets a solution mirrored
  top to bottom, with no warning: about 2650 arcsec off at the corners of one field.
- SIP distortion terms are dropped: the solution equals plain TAN, 14 to 16 arcsec off
  at the corners against TAN with SIP.
- Before any process that uses the solution (SPFC, SPCC, MGC, annotation), compare
  `w.imageToCelestial(px, py)` with an independent library at `(px - 0.5, py - 0.5)`.
- Workaround for a mirrored field: reverse the rows and rewrite the WCS outside
  PixInsight, run the process, mirror back. FastRotation in automation mode hung.
