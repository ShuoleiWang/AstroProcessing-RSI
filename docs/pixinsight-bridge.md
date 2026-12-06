# The PixInsight bridge

`astro_rsi.pi` runs PixInsight processes without anyone at the keyboard and
treats nothing as done until it has been checked. This page describes the model,
what a session guarantees, and the PixInsight behaviours a caller must know.

## The model

```python
PiSession(
    opens={"rgb": Path(...)},  # view id -> file to open first
    steps=(step, step, ...),  # run in order, in one instance
    saves={"rgb": Path(...)},  # view id -> new FITS file, written at the end
    timeout_seconds=1800,  # from the launch, start-up included; at most 6 hours
)
```

A **step** (`PiStep`) is one execution of one process on one view, optionally under a
mask, or a piece of raw JavaScript. It carries every parameter the result depends on.
The builders in `pi/steps.py` make them:

```python
invert = steps.pixel_math(
    "invert",  # the step's id, unique within the session
    "picture",  # the view it runs on
    expression="1 - $T",
    symbols="",
    rescale=False,
    truncate=True,
    use_64bit=False,
    new_image=None,
    mask=None,
)
```

`steps.spcc`, `steps.blur_xterminator`, `steps.solve` and the others follow the same
pattern; each builder's docstring names the process it wraps.

A builder's arguments that change pixels have no defaults: the caller states them, and
the builder fills in every other parameter of the process with a fixed value. Nothing
is inherited from the process's last use in the PixInsight you work in.

`run_session(session, workdir, config)` returns a `PiSessionResult`: a status, one
result per step with its duration and the console values it captured, the saved files
that were verified, the versions of PixInsight and of each RC-Astro tool that ran, and
the conclusion line it printed.

| status | meaning |
|---|---|
| `OK` | Every step reported success and every saved file was read back and agrees with what PixInsight recorded. |
| `FAILED` | A step, a save, a check or the read-back failed. |
| `TIMEOUT` | The session ran out of time and PixInsight was ended. |
| `NOT_STARTED` | The session's script never ran: the session was refused before launch, or PixInsight left no result record. |

An interrupt or an error inside the runner itself is not returned: the conclusion
line is printed and the exception is raised again.

## What happens in a session

1. **Refuse what cannot be done cleanly.** A work folder that already holds a script,
   result or log; a timeout outside 1 second to 6 hours; a save target that exists,
   is named twice, does not end in `.fits` or `.fit`, or whose folder is missing; an
   input that is missing; a step the script cannot express; a PixInsight executable
   that is not there; an RC-Astro step without a settings file to put back: each ends
   the session as `NOT_STARTED` before anything is written or launched, so the
   corrected session can use the same work folder.
2. **Write one script.** The session is embedded as ASCII-only JSON in a generated
   JavaScript file together with `pi/runtime.js`, the code that runs it inside
   PixInsight. The same session always renders to the same bytes.
   `run_session(..., dry_run=True)` stops here: it returns `NOT_STARTED` and leaves
   the script to read.
3. **Take the lock.** One session of this tool runs at a time per user account
   (`~/.local/share/astro-rsi/pixinsight.lock`). A second one refuses at once, or
   queues for up to `ASTRO_RSI_LOCK_WAIT` seconds (at most 30 minutes).
4. **Make sure no earlier session's PixInsight is still running.** A session that was
   killed can leave its PixInsight behind; the next one refuses while it runs.
5. **Wait for other PixInsight instances to leave.** If a PixInsight is running that
   this tool did not launch, the session waits, at most
   `other_pixinsight_wait_seconds` (600 by default) in all, for it to exit and then
   for the RC-Astro settings file to stay unchanged for `settings_quiet_seconds` (60
   by default). If that does not happen in time, it refuses. It never closes or
   signals an instance that is not its own. Both waits are optional keys of the
   configuration file.
6. **Copy the RC-Astro settings aside.** See [the settings guard](#the-rc-astro-settings-guard).
7. **Launch a new instance** with
   `-n --automation-mode --no-splash --no-focus-stealing --no-startup-scripts -r=<script> --force-exit`,
   in its own process group, with its console in `pixinsight.log` in the work folder.
8. **Run the steps.** The script opens the files, runs each step, records each one's
   status and the console text it produced, saves the views, and records for every
   saved file its shape, its count of finite samples and its channel medians.
9. **End it.** On a timeout, an interrupt or any error, the whole process group is
   killed before anything else unwinds; processes PixInsight left behind after a
   normal exit are killed too. Ctrl-C always counts as an interrupt. SIGTERM and
   SIGHUP do when `run_session` is called on the main thread and the caller has not
   installed handlers of its own; a caller that has must turn them into exceptions
   itself.
10. **Put the settings back** and release the lock.
11. **Read every saved file back.** A file counts as saved only if it exists, is
    32-bit float, and has the shape, the finite-sample count and the medians the
    script recorded. Only then is the session `OK`, and only such files are in the
    result's `saved`.
12. **Print one conclusion line**, on every one of these paths.

## The RC-Astro settings guard

BlurXTerminator, NoiseXTerminator and StarXTerminator keep their settings in one file
that every PixInsight instance shares, and they rewrite it when they run. An
unattended run must not change the settings you use by hand.

- Before launch the file is copied to a private folder (mode 0700, file 0600) in the
  state directory (`~/.local/share/astro-rsi`, or `ASTRO_RSI_STATE_DIR`),
  beside a marker naming the owning process and its start time.
- After the session it is put back, with interrupts held until that is done, so the
  file is byte-identical to what it was. This is the one existing file the bridge
  ever replaces.
- If the process is killed mid-session, the next session finds the copy and, once the
  killed session's PixInsight has exited, puts it back before it launches its own.
  When it cannot tell whether the owner of a copy is gone, it refuses and says what
  to do.
- If another PixInsight ran during the session (or the bridge could not tell whether
  one did) and the file changed, it is left as found, because the change may be that
  instance's, and the conclusion line says so.

The file holds licence material. It is handled only as opaque bytes: copied, compared
byte for byte, and hashed in memory to notice a change. It is never parsed, logged or
printed. `doctor` checks only that it exists.

## PixInsight behaviours a caller must know

**Results are clipped to [0, 1] without notice.** A process whose output exceeds 1
(a colour calibration that scales a channel up, a deconvolution that sharpens a star
core) loses those values silently. `pixels.fit_unit_map` maps the data onto [0, 1];
a caller that runs such a process must map onto a smaller part of the range and
count the pixels at 1.0 in what comes back. This version does not do that for you.

**A WCS with `CD1_2 <= 0` is read mirrored (PixInsight 1.9.5).** And only the TAN
part of a TAN+SIP solution is used. `pixels.tan_header_for_pixinsight` fits a
TAN-only solution to the full one over a grid, says how far the two differ, and
tells the caller to reverse the rows when the fitted `CD1_2` is not positive;
`write_unit_fits` and `read_unit_fits` do the reversal and undo it.

**Image coordinates are not pixel indices.** PixInsight places image coordinate
(x, y) at the 0-based pixel (x - 0.5, y - 0.5). Passing
`wcs_checks={view id: points}` to `run_session` makes the script compare
PixInsight's coordinates at given places with yours and fail the session beyond
`wcs_tolerance_arcsec` (0.1 by default). Each point is
`{"x": ..., "y": ..., "ra_deg": ..., "dec_deg": ...}` with x and y in PixInsight
image coordinates of the file as written; `pixels.wcs_check_points` makes them.

**A save can stop half-way.** Views are saved only after every step succeeded. The
script writes each file under a partial name and renames it when PixInsight has
finished writing; a save that fails removes its partial file. The read-back in
step 11 is what decides: a file that a session which then failed had already
finished stays on disk, but it is not in the result's `saved`.

**A TIFF is not one of the session's saves.** `pi.save_tiff16` is a step that writes
a 16-bit TIFF of a view. The runner does not know about that file: it neither
refuses an existing target up front nor reads the file back. Check it with
`pi.verify_tiff16` after the session.

## What has been run on a real PixInsight

The tests cover the bridge with a stand-in for the PixInsight executable. What only a
real instance can show is recorded in `pi/verified.json`: for each process a builder
wraps, the PixInsight version and build it ran on, the date, and what was measured of
its result (for example, that ArcsinhStretch equals its formula to 1e-7), or, where
nothing was measured, that it ran through its builder. `astro-rsi doctor` lists
the builders that have no entry for the installed version.

## What a session leaves on disk

In the work folder: `session.js` (the script), `result.json` (what the script
recorded) and `pixinsight.log` (the console). A work folder is used once: after a
session that wrote its script, a second attempt needs a new one. The saved files are
where the session said. In the state
directory the lock file stays; a session that was killed also leaves there the record
of its PixInsight and the copy of the settings file, which the next session uses to
clean up.
