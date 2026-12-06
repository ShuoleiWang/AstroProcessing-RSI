"""Run one ``PiSession`` in a new, unattended PixInsight instance and verify its outputs.

A session checks everything it can before writing anything, renders its script into a new
work folder, takes this user's one session lock, waits until no PixInsight it did not launch
is running (the RC-Astro settings file is shared), copies the RC-Astro settings aside,
launches PixInsight in its own process group and waits for it, then reads the result file the
script wrote and every saved file back. Every exit path prints exactly one conclusion line
(`_finish`). Keeping sessions apart lives in `isolation`, reading results back in `readback`.
"""

from __future__ import annotations

import dataclasses
import math
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

from ..contracts import PiSession, PiSessionResult, PiStepResult, StepStatus
from . import isolation, readback
from .config import Config
from .paths import scrub_paths
from .process import deliver, signals_deferred
from .rcastro import (
    INFLIGHT,
    RcAstroBusy,
    RcAstroRestoreError,
    RcAstroUnsafe,
    rcastro_guard,
    shown,
    state_dir,
)
from .script import WCS_TOLERANCE_ARCSEC, render_session

SCRIPT_NAME = "session.js"
RESULT_NAME = "result.json"
LOG_NAME = "pixinsight.log"
FLAGS = ("-n", "--automation-mode", "--no-splash", "--no-focus-stealing", "--no-startup-scripts")
# processes that read and write the RC-Astro settings file
RC_ASTRO_PROCESSES = frozenset({"BlurXTerminator", "NoiseXTerminator", "StarXTerminator"})
MAX_TIMEOUT_SECONDS = 6 * 3600
FITS_SUFFIXES = (".fits", ".fit")  # the runtime writes FITS and derives its partial name from these
ENDING_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class SignalExit(SystemExit):
    """SIGTERM or SIGHUP during a session. It exits with 128 + the signal number, the status a
    shell reports for a process that signal ended."""

    def __init__(self, signum: int) -> None:
        """The exception for signal ``signum``."""
        super().__init__(128 + signum)
        self.signum = signum


def _raise_signal_exit(signum: int, frame: object) -> None:
    """The handler `_signals_interrupt` installs."""
    raise SignalExit(signum)


@contextmanager
def _signals_interrupt() -> Iterator[None]:
    """For the block, SIGTERM and SIGHUP raise `SignalExit` as Ctrl-C raises KeyboardInterrupt,
    so a session they end still kills PixInsight, puts the settings back and prints its line.
    Only a default handler is replaced, so a caller's own handler stays; off the main thread,
    where no handler can be set, nothing changes."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    replaced = {
        sig: signal.signal(sig, _raise_signal_exit)
        for sig in ENDING_SIGNALS
        if signal.getsignal(sig) == signal.SIG_DFL
    }
    try:
        yield
    finally:
        for sig, handler in replaced.items():
            signal.signal(sig, handler)


# ---------------------------------------------------------------- the conclusion line


def _finish(
    status: StepStatus,
    why: str,
    *,
    steps: Sequence[PiStepResult],
    t0: float,
    saved: Mapping[str, Path] | None = None,
    startup: float | None = None,
    note: str = "",
    record: object = None,
) -> PiSessionResult:
    """The result and its one conclusion line. The line holds no wall-clock numbers (they
    are the result's ``seconds`` and ``startup_seconds``), so the same outcome gives the
    same line."""
    saved = dict(saved or {})
    ok = sum(1 for s in steps if s.status == "OK")
    seconds = time.monotonic() - t0
    why, note = scrub_paths(why), scrub_paths(note)
    line = (
        f"PixInsight session {status}: {why}; steps {ok}/{len(steps)} OK, "
        f"{len(saved)} saves verified{note}"
    )
    print(line, flush=True)
    return PiSessionResult(
        status,
        tuple(steps),
        saved,
        seconds,
        line,
        startup_seconds=startup,
        wcs_error_arcsec=readback.wcs_errors(steps),
        versions=readback.versions(record),
    )


def _notes(exc: BaseException) -> str:
    """Notes the RC-Astro guard attached (a failed restore), for the conclusion line."""
    return "".join(f"; {n}" for n in getattr(exc, "__notes__", ()))


# ---------------------------------------------------------------- the session


def run_session(
    session: PiSession,
    workdir: Path,
    config: Config,
    *,
    wcs_checks: Mapping[str, list[dict]] | None = None,
    wcs_tolerance_arcsec: float = WCS_TOLERANCE_ARCSEC,
    dry_run: bool = False,
) -> PiSessionResult:
    """Write the script into ``workdir``, run it under the lock and the RC-Astro guard,
    and verify every saved file by reading it back. Prints one conclusion line.

    The session runs in its own new instance and does not start beside a PixInsight it did not
    launch: it waits up to ``config.other_pixinsight_wait_seconds`` for that one to exit and for
    the RC-Astro settings file to stay unchanged ``config.settings_quiet_seconds`` after it, then
    refuses. The RC-Astro settings file is copied before launch and put back afterwards; when
    another PixInsight appeared meanwhile (noted, not touched) and the file changed, it is left
    as found, because the change may be that instance's.
    The timeout counts from the launch, so it includes PixInsight's start-up. Ctrl-C, SIGTERM
    and SIGHUP end the session the same way (`_signals_interrupt`) and propagate."""
    t0 = time.monotonic()
    with _signals_interrupt():
        try:
            result = _run(session, workdir, config, wcs_checks, wcs_tolerance_arcsec, dry_run, t0)
            return dataclasses.replace(
                result, solve_vs_engine_arcsec=readback.solve_vs_engine(session, result.steps)
            )
        except Exception as exc:
            _finish(
                "FAILED",
                f"internal error {exc.__class__.__name__}: {exc}{_notes(exc)}",
                steps=[],
                t0=t0,
            )
            raise
        except BaseException as exc:  # KeyboardInterrupt, SystemExit: PixInsight was already ended
            try:
                record = readback.read_record(Path(workdir).absolute() / RESULT_NAME)
                steps = readback.step_results(session, record)
            except Exception:
                record, steps = None, []
            _finish(
                "FAILED",
                f"interrupted ({exc.__class__.__name__}); PixInsight ended{_notes(exc)}",
                steps=steps,
                t0=t0,
                record=record,
            )
            raise


@dataclasses.dataclass(frozen=True)
class _Exit:
    """How PixInsight ended."""

    timed_out: bool
    code: int | None  # PixInsight's exit code; None after a timeout
    launched_at: float  # epoch seconds of the launch
    kill_note: str  # what killing its process group did, for the conclusion line
    gone: bool  # no member of PixInsight's process group is left


@dataclasses.dataclass(frozen=True)
class _Ran:
    """What a session that launched PixInsight knows when PixInsight has ended."""

    exit: _Exit
    waited: float  # seconds waited for other instances before the start
    recovered: str  # the settings guard's note on a copy left by an interrupted session
    earlier: str  # the note on an earlier session's removed record
    others: isolation.Others


@dataclasses.dataclass
class _Phase:
    """What the session is doing now, named in the message of a failure."""

    doing: str


def _run(
    session: PiSession,
    workdir: Path,
    config: Config,
    wcs_checks: Mapping[str, list[dict]] | None,
    wcs_tolerance_arcsec: float,
    dry_run: bool,
    t0: float,
) -> PiSessionResult:
    """The life of a session: check and write it, launch PixInsight under the lock and the
    settings guard once no other instance runs, then conclude from what it left."""
    pending = readback.step_results(session, None)
    workdir = Path(workdir).absolute()
    refusal = _prepare(session, workdir, config, wcs_checks, wcs_tolerance_arcsec, dry_run)
    if refusal is not None:
        return _finish("NOT_STARTED", refusal, steps=pending, t0=t0)
    ran = _launch_guarded(session, workdir, config, pending, t0)
    if isinstance(ran, PiSessionResult):
        return ran
    return _conclude(session, workdir / RESULT_NAME, config, ran, t0)


def _timeout_refusal(timeout: object) -> str | None:
    """Why ``timeout`` is not a session timeout: a number of seconds from 1 to
    MAX_TIMEOUT_SECONDS."""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, int | float)
        or not math.isfinite(timeout)
        or not 1 <= timeout <= MAX_TIMEOUT_SECONDS
    ):
        return (
            f"timeout_seconds must be a number from 1 to {MAX_TIMEOUT_SECONDS} s, got {timeout!r}"
        )
    return None


def _save_refusal(saves: Mapping[str, Path]) -> str | None:
    """Why the save targets cannot be written: one that is not a FITS name, is named twice,
    exists, or lies in a folder that does not exist."""
    seen: dict[str, str] = {}
    for vid, p in saves.items():
        target = Path(p)
        if target.suffix.lower() not in FITS_SUFFIXES:
            return f"save target of {vid} is not a .fits or .fit file: {target.name}"
        key = os.path.normpath(target)
        if key in seen:
            return f"save targets of {seen[key]} and {vid} are the same file: {target.name}"
        seen[key] = vid
        if target.exists():
            return f"save target of {vid} exists: {target.name}"
        if not target.parent.is_dir():
            return f"the folder of the save target of {vid} does not exist: {target.name}"
    return None


def _prepare(
    session: PiSession,
    workdir: Path,
    config: Config,
    wcs_checks: Mapping[str, list[dict]] | None,
    wcs_tolerance_arcsec: float,
    dry_run: bool,
) -> str | None:
    """Check the work folder, the timeout, the inputs and outputs and what the launch needs,
    then write the script; why the session does not start, or None to launch it. Every
    refusal comes before anything is written, so a corrected retry can use the same folder."""
    script, result = workdir / SCRIPT_NAME, workdir / RESULT_NAME
    for p in (script, result, workdir / LOG_NAME):
        if p.exists():
            return (
                f"{p.name} already exists in the work directory "
                "(each attempt needs a new session directory)"
            )
    refusal = _timeout_refusal(session.timeout_seconds) or _save_refusal(session.saves)
    if refusal is not None:
        return refusal
    for vid, p in session.opens.items():
        if not Path(p).is_file():
            return f"input of {vid} missing: {Path(p).name}"
    try:
        text = render_session(session, result, wcs_checks, wcs_tolerance_arcsec)
    except ValueError as exc:
        return f"session not renderable: {exc}"
    if not dry_run:
        if not os.access(config.executable, os.X_OK):
            return f"PixInsight executable missing in {config.pixinsight_app.name}"
        rc_astro = sorted({s.process for s in session.steps} & RC_ASTRO_PROCESSES)
        if rc_astro and not config.rcastro_settings.is_file():
            return (
                f"{', '.join(rc_astro)} would run but the RC-Astro settings file "
                f"{config.rcastro_settings.name} is absent, so the settings it creates could not "
                "be put back; open one of the RC-Astro tools once in PixInsight to create it"
            )
    workdir.mkdir(parents=True, exist_ok=True)
    with open(script, "x", encoding="utf-8") as fh:
        fh.write(text)
    if dry_run:
        return f"dry run, script written to {script.name}"
    return None


def _launch_guarded(
    session: PiSession,
    workdir: Path,
    config: Config,
    pending: list[PiStepResult],
    t0: float,
) -> _Ran | PiSessionResult:
    """Under the session lock, refuse beside an earlier session's PixInsight, wait until no
    other instance runs, and run PixInsight inside the RC-Astro settings guard. Returns what
    the run left, or the finished result when the session did not start or the guard
    failed."""
    others = isolation.Others()
    phase = _Phase("taking the session lock")
    pixinsight_ran = False
    try:
        with isolation.session_lock():
            phase.doing = "reading the record of an earlier session"
            earlier = isolation.earlier_session()
            phase.doing = "waiting for another PixInsight to exit"
            waited, refusal = isolation.wait_until_alone(
                config.rcastro_settings,
                config.other_pixinsight_wait_seconds,
                config.settings_quiet_seconds,
            )
            if refusal is not None:
                return _finish("NOT_STARTED", refusal, steps=pending, t0=t0)
            phase.doing = "copying the RC-Astro settings aside"
            with rcastro_guard(config.rcastro_settings, others.leave_changed) as recovered:
                others.sample()
                ended = _launch(
                    config.executable,
                    workdir / SCRIPT_NAME,
                    workdir,
                    session.timeout_seconds,
                    phase,
                    others.sample,
                )
                pixinsight_ran = True
    except (isolation.LockBusy, RcAstroBusy, RcAstroUnsafe, isolation.SessionBusy) as exc:
        return _finish("NOT_STARTED", str(exc), steps=pending, t0=t0)
    except OSError as exc:
        if not pixinsight_ran:
            return _finish(
                "NOT_STARTED",
                f"{phase.doing} failed ({exc.__class__.__name__}: {exc})",
                steps=pending,
                t0=t0,
            )
        record = readback.read_record(workdir / RESULT_NAME)
        return _finish(
            "FAILED",
            f"PixInsight ran, then the RC-Astro settings guard failed "
            f"({exc.__class__.__name__}); the settings may not be restored, the saved copy is in "
            f"{shown(state_dir() / INFLIGHT)}",
            steps=readback.step_results(session, record),
            t0=t0,
            record=record,
        )
    except RcAstroRestoreError as exc:
        record = readback.read_record(workdir / RESULT_NAME)
        return _finish(
            "FAILED",
            str(exc),
            steps=readback.step_results(session, record),
            t0=t0,
            record=record,
        )
    return _Ran(ended, waited, recovered, earlier, others)


def _launch(
    exe: Path,
    script: Path,
    workdir: Path,
    timeout: float,
    phase: _Phase,
    sample: Callable[[int], None],
) -> _Exit:
    """Run PixInsight and say how it ended; ``phase`` names what this is doing, for a
    failure's message.

    PixInsight runs in its own session, recorded in `isolation.session_record_path` until its
    whole group is gone, so a signal or other exception reaches only this process: on any
    exception the group is killed before it propagates, and the lock and the settings guard
    around the launch unwind only after PixInsight ended. A signal while PixInsight is being
    started is held until it can be handled that way. Members of the group left after a normal
    exit are killed too; when any survives, the record stays and later sessions refuse while
    one runs. ``sample`` is called with PixInsight's pid every OTHERS_POLL_SECONDS while it
    runs."""
    phase.doing = "creating the PixInsight log in the work folder"
    with open(workdir / LOG_NAME, "xb") as log:
        launched_at = time.time()
        proc = None
        try:
            with signals_deferred() as noted:
                phase.doing = "starting PixInsight"
                proc = subprocess.Popen(
                    [str(exe), *FLAGS, f"-r={script}", "--force-exit"],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    cwd=workdir,
                    start_new_session=True,
                )
                phase.doing = (
                    "recording PixInsight's pid beside the session lock (PixInsight was ended)"
                )
                isolation.record_session(proc.pid)
                phase.doing = "running PixInsight"
            deliver(noted)  # now, to the handlers in place
            deadline = time.monotonic() + timeout
            while True:
                poll = min(isolation.OTHERS_POLL_SECONDS, deadline - time.monotonic())
                try:
                    code = proc.wait(timeout=max(0.0, poll))
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        raise
                    sample(proc.pid)
        except subprocess.TimeoutExpired:
            kill = isolation.kill_group(proc)  # type: ignore[arg-type]
            isolation.forget_session(kill.gone)
            if kill.interrupt is not None:
                raise kill.interrupt from None
            return _Exit(True, None, launched_at, kill.note, kill.gone)
        except BaseException as exc:
            if proc is not None:
                kill = isolation.kill_group(proc)
                isolation.forget_session(kill.gone)
                if not kill.gone:
                    exc.add_note(
                        f"processes of PixInsight's group (pid {proc.pid}) survived SIGKILL; "
                        "later sessions refuse while one runs"
                    )
            raise
        kill_note, gone, interrupt = "", True, None
        if isolation.group_exists(proc.pid):
            kill = isolation.kill_group(proc)
            kill_note = "; processes PixInsight left behind were killed" if kill.gone else kill.note
            gone, interrupt = kill.gone, kill.interrupt
        isolation.forget_session(gone)
        if interrupt is not None:
            raise interrupt
        return _Exit(False, code, launched_at, kill_note, gone)


# ---------------------------------------------------------------- concluding


def _run_notes(ran: _Ran, config: Config) -> str:
    """The notes the conclusion line carries after PixInsight ran."""
    notes = (
        f"; note: waited {ran.waited:.1f} s before starting: another PixInsight ran, and the "
        f"RC-Astro settings were copied once it had left and the file had been unchanged for "
        f"{config.settings_quiet_seconds:g} s"
        if ran.waited
        else ""
    )
    notes += ran.others.notes()
    if ran.recovered:
        notes += f"; note: {ran.recovered}"
    if ran.earlier:
        notes += f"; note: {ran.earlier}"
    if not ran.exit.timed_out and ran.exit.gone:
        notes += ran.exit.kill_note
    return notes


def _conclude(
    session: PiSession, result: Path, config: Config, ran: _Ran, t0: float
) -> PiSessionResult:
    """The session's result once PixInsight has ended: a surviving process group, a result
    file of another format, a timeout, a missing, unreadable or failed result file, or the
    saves read back."""
    ended = ran.exit
    notes = _run_notes(ran, config)
    record = readback.read_record(result)
    steps = readback.step_results(session, record, timed_out=ended.timed_out)
    if not ended.gone:
        return _finish(
            "FAILED",
            f"processes of PixInsight's group survived SIGKILL{ended.kill_note}; its record "
            f"stays in {isolation.session_record_path().name} and later sessions refuse while "
            "one runs",
            steps=steps,
            t0=t0,
            note=notes,
            record=record,
        )
    foreign = readback.format_error(record)
    if foreign is not None:
        return _finish(
            "FAILED", f"{foreign} (exit code {ended.code})", steps=steps, t0=t0, note=notes
        )
    startup = None
    if isinstance(record, dict) and record.get("started_ms"):
        startup = round(record["started_ms"] / 1000 - ended.launched_at, 3)
    if ended.timed_out:
        unstarted = "" if record is not None else ", before the script started"
        return _finish(
            "TIMEOUT",
            f"killed after {session.timeout_seconds} s{ended.kill_note}{unstarted}",
            steps=steps,
            t0=t0,
            startup=startup,
            note=notes,
            record=record,
        )
    if record is None:
        return _finish(
            "NOT_STARTED",
            f"no result file (PixInsight exit code {ended.code})",
            steps=steps,
            t0=t0,
            note=notes,
        )
    if not isinstance(record, dict):
        return _finish(
            "FAILED",
            f"result file unreadable (exit code {ended.code})",
            steps=steps,
            t0=t0,
            startup=startup,
            note=notes,
        )
    if record.get("status") != "OK":
        why = record.get("error") or "session did not finish"
        if record.get("status") == "RUNNING":
            why = f"PixInsight stopped mid-session (exit code {ended.code})"
        failed = [s.id for s in steps if s.status == "FAILED"]
        return _finish(
            "FAILED",
            f"{why}{' in ' + ', '.join(failed) if failed else ''}",
            steps=steps,
            t0=t0,
            startup=startup,
            note=notes,
            record=record,
        )
    saved, problems = readback.check_saves(session, record)
    finish = dict(steps=steps, saved=saved, t0=t0, startup=startup, note=notes, record=record)
    if problems:
        return _finish("FAILED", "read-back: " + "; ".join(problems), **finish)
    if any(s.status != "OK" for s in steps):
        return _finish("FAILED", "a step did not report OK", **finish)
    return _finish("OK", "all steps and saves verified", **finish)
