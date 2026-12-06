"""Keep a session apart from every other PixInsight.

This user's one session lock, the record of the PixInsight a running session launched (so a
later session can tell whether it still runs), that PixInsight's process group and how it is
killed, and the PixInsight instances this tool did not launch, which a session waits for and
never touches.
"""

from __future__ import annotations

import dataclasses
import fcntl
import json
import math
import os
import signal
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from .process import exists, start_time, state
from .rcastro import DEFAULT_STATE_DIR, settings_signature, shown

LOCK_NAME = "pixinsight.lock"
SESSION_RECORD_NAME = "pixinsight-session.json"
LOCK_ENV = "ASTRO_RSI_PI_LOCK"
KILL_WAIT_SECONDS = 30.0
MAX_LOCK_WAIT_SECONDS = 1800.0
LOCK_POLL_SECONDS = 2.0
OTHERS_POLL_SECONDS = 2.0  # the cadence at which other PixInsight instances are looked for
QUIET_REASON = (
    "it is copied only once quiet, so a put-back by the other instance's own chain is not "
    "undone at this session's end"
)
SHARED_SETTINGS = (
    "the RC-Astro settings file is shared, so a change made while two instances run cannot be "
    "attributed, and the other instance is not ours to touch"
)


class LockBusy(RuntimeError):
    """Another session of this tool holds the session lock."""


class SessionBusy(RuntimeError):
    """An earlier session's PixInsight, or a member of its process group, may still be running."""


# ---------------------------------------------------------------- the session lock


def _test_lock() -> Path | None:
    """``ASTRO_RSI_PI_LOCK``, honoured only inside a pytest test."""
    env = os.environ.get(LOCK_ENV)
    return Path(env) if env and os.environ.get("PYTEST_CURRENT_TEST") else None


def lock_path() -> Path:
    """The one lock of this user: ``pixinsight.lock`` in the default state directory, whatever
    TMPDIR or ASTRO_RSI_STATE_DIR say, so every process of this tool finds the same file."""
    test = _test_lock()
    if test is not None:
        return test
    home = DEFAULT_STATE_DIR.expanduser()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return home / LOCK_NAME


def _bounded_wait(wanted: object) -> float:
    """``wanted`` seconds capped at 30 minutes; anything not a finite non-negative number
    (NaN, infinities, negatives, text) means 0: refuse at once."""
    try:
        value = float(wanted)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value) or value < 0.0:
        return 0.0
    return min(value, MAX_LOCK_WAIT_SECONDS)


def lock_wait_seconds() -> float:
    """How long a session may queue for the lock: ``ASTRO_RSI_LOCK_WAIT`` seconds,
    0 by default or when the value is not a finite non-negative number, never more than
    30 minutes."""
    return _bounded_wait(os.environ.get("ASTRO_RSI_LOCK_WAIT", "0"))


@contextmanager
def session_lock(path: Path | None = None, wait_seconds: float | None = None) -> Iterator[None]:
    """One session of this tool at a time on this machine: holds ``path`` (default
    ``lock_path()``). A busy lock is retried for ``wait_seconds`` (default:
    ``lock_wait_seconds()``), then raises LockBusy."""
    wait = lock_wait_seconds() if wait_seconds is None else _bounded_wait(wait_seconds)
    with _flock(path or lock_path(), time.monotonic() + wait, wait):
        yield


@contextmanager
def _flock(path: Path, deadline: float, wait: float) -> Iterator[None]:
    """Hold an exclusive ``flock`` on ``path``, polling every LOCK_POLL_SECONDS until
    ``deadline``."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    waited = f" after waiting {wait:.0f} s" if wait else ""
                    raise LockBusy(
                        f"another PixInsight session of this tool holds {shown(path)}{waited}"
                    ) from None
                time.sleep(LOCK_POLL_SECONDS)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


# ---------------------------------------------------------------- other PixInsight instances


def other_pixinsight_pids() -> tuple[int, ...] | None:
    """Running PixInsight processes (the user's own, or anyone's), from ``pgrep -x PixInsight``;
    None when pgrep cannot answer in 5 s."""
    try:
        done = subprocess.run(
            ["pgrep", "-x", "PixInsight"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode not in (0, 1):  # 1: none matched
        return None
    return tuple(int(x) for x in done.stdout.split() if x.isdigit())


def _pids(pids: tuple[int, ...] | None) -> str:
    """Process ids for a message."""
    return "unknown, pgrep did not answer" if pids is None else ", ".join(map(str, pids))


def _wait_for_others(
    settings: Path, wait: float, quiet: float
) -> tuple[float, tuple[int, ...] | None, bool]:
    """Wait, in steps of OTHERS_POLL_SECONDS and up to ``wait`` seconds in all, until no
    PixInsight runs and, when one ran at the start, until ``settings`` has then been unchanged
    for ``quiet`` seconds (the other instance's own chain may still put its backup back).
    Returns (seconds waited, 0 when none ran at the start; the last instances seen: empty when
    none, None when pgrep could not answer; whether the file was quiet)."""
    start, first = time.monotonic(), True
    signature, since = None, None
    while True:
        pids = other_pixinsight_pids()
        now = time.monotonic() - start
        if pids == ():
            if first:
                return 0.0, pids, True
            seen = settings_signature(settings)
            if since is None or seen != signature:
                signature, since = seen, now
            elif now - since >= quiet:
                return now, pids, True
        else:
            first, since = False, None
        if now >= wait:
            return now, pids, False
        time.sleep(min(OTHERS_POLL_SECONDS, max(0.0, wait - now)))


def wait_until_alone(settings: Path, wait: float, quiet: float) -> tuple[float, str | None]:
    """Wait for other PixInsight instances to exit and the RC-Astro ``settings`` to be quiet
    (`_wait_for_others`); returns (seconds waited, why the session may not start or None)."""
    waited, pids, was_quiet = _wait_for_others(settings, wait, quiet)
    if pids != ():
        return waited, (
            f"another PixInsight is running (pid {_pids(pids)}) after waiting "
            f"{waited:.0f} s; {SHARED_SETTINGS}"
        )
    if not was_quiet:
        return waited, (
            f"the RC-Astro settings file had not been unchanged for "
            f"{quiet:g} s after another PixInsight left, within "
            f"{waited:.0f} s of waiting; {QUIET_REASON}"
        )
    return waited, None


class Others:
    """The PixInsight instances this session did not launch, seen between its start and its
    end."""

    def __init__(self) -> None:
        """Nothing seen yet."""
        self.pids: dict[int, None] = {}  # insertion-ordered set of the pids seen
        self.unknown = False  # pgrep did not answer at least once
        self.left = False  # the settings guard left a changed file as found

    def sample(self, own: int | None = None) -> None:
        """Note the running instances outside the process group ``own`` (this session's)."""
        pids = other_pixinsight_pids()
        if pids is None:
            self.unknown = True
            return
        for pid in pids:
            if pid != own and not _in_group(pid, own):
                self.pids[pid] = None

    def leave_changed(self) -> bool:
        """Asked by the settings guard when the file changed: leave it when another instance
        was seen."""
        self.sample()
        self.left = bool(self.pids) or self.unknown
        return self.left

    def notes(self) -> str:
        """The notes for the conclusion line: what was seen, and a settings file left as
        found."""
        out = ""
        if self.pids:
            out += (
                f"; note: another PixInsight was running (pid {_pids(tuple(self.pids))}), "
                "left untouched"
            )
        if self.unknown:
            out += (
                "; note: whether another PixInsight ran could not always be told "
                "(pgrep did not answer)"
            )
        if self.left:
            who = (
                f"another PixInsight (pid {_pids(tuple(self.pids))})"
                if self.pids
                else "a PixInsight that could not be ruled out"
            )
            out += (
                f"; note: the RC-Astro settings changed while {who} ran and were left as found, "
                "because the change may be that instance's"
            )
        return out


def _in_group(pid: int, group: int | None) -> bool:
    """Whether process ``pid`` belongs to the process group ``group``."""
    if group is None:
        return False
    try:
        return os.getpgid(pid) == group
    except OSError:
        return False


# ---------------------------------------------------------------- PixInsight's process group

GroupState = Literal["running", "zombies", "gone", "unknown"]


def _signal_group(pgid: int, sig: int) -> GroupState:
    """Send ``sig`` to the group: "running" when a member took it, "gone" when none is left,
    "zombies" when only members that have exited and wait to be reaped are left (macOS answers
    those with EPERM, for as long as launchd has not reaped them), "unknown" when that cannot
    be told apart."""
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return _members(pgid)
    return "running"


def _members(pgid: int) -> GroupState:
    """What ``ps`` lists of the group: "zombies" when every member has exited, "running" when
    one has not (a member that refused the signal), "gone" when none is left, "unknown" when
    ps cannot answer in 5 s."""
    try:
        out = subprocess.run(
            ["ps", "-A", "-o", "pgid=,stat="], capture_output=True, text=True, timeout=5, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    stats = [
        f[1]
        for f in (line.split() for line in out.splitlines())
        if len(f) == 2 and f[0] == str(pgid)
    ]
    if not stats:
        return "gone"
    return "zombies" if all(s.startswith("Z") for s in stats) else "running"


def group_exists(pgid: int) -> bool:
    """Whether a member of the group may still run: one that has exited cannot."""
    return _signal_group(pgid, 0) in ("running", "unknown")


@dataclasses.dataclass(frozen=True)
class Kill:
    """The outcome of `kill_group`."""

    note: str  # what happened, for the conclusion line
    gone: bool  # no member of the group is left
    interrupt: BaseException | None  # the first interrupt that arrived during the kill


def kill_group(proc: subprocess.Popen) -> Kill:
    """SIGKILL the process group and wait (up to KILL_WAIT_SECONDS) until the leader is reaped
    and no member remains; members that have exited and are not yet reaped count as gone at
    the deadline, members whose state cannot be read do not. An interrupt does not cut the kill
    short: the first one is returned, for the caller to raise once the kill is done."""
    deadline = time.monotonic() + KILL_WAIT_SECONDS
    pending: BaseException | None = None
    while True:
        try:
            _signal_group(proc.pid, signal.SIGKILL)
            try:
                proc.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                return Kill("; PixInsight did not exit after SIGKILL", False, pending)
            while True:
                left = _signal_group(proc.pid, signal.SIGKILL)  # members forked meanwhile
                if left == "gone":
                    return Kill("; process group killed", True, pending)
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            if left == "zombies":
                return Kill("; process group killed (exited members not yet reaped)", True, pending)
            return Kill("; processes of the killed group remain", False, pending)
        except BaseException as exc:  # SIGINT, SIGTERM or SIGHUP during the kill
            pending = pending or exc
            if time.monotonic() >= deadline:
                return Kill(
                    "; interrupted again while killing PixInsight",
                    not group_exists(proc.pid),
                    pending,
                )


# ---------------------------------------------------------------- the record of a running session


def session_record_path() -> Path:
    """Where a running session records its PixInsight (pid and start time), beside the lock."""
    return lock_path().with_name(SESSION_RECORD_NAME)


def record_session(pid: int) -> None:
    """Write the session record of PixInsight ``pid`` through a temporary file."""
    path = session_record_path()
    staged = path.with_name(path.name + ".part")
    record = json.dumps({"pid": pid, "started": start_time(pid)})
    try:
        staged.write_text(record, encoding="utf-8")
        os.replace(staged, path)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def forget_session(gone: bool) -> None:
    """Remove the session record once PixInsight's whole group is gone; otherwise it stays."""
    if gone:
        session_record_path().unlink(missing_ok=True)


def earlier_session() -> str:
    """'' when no earlier session left a record, a note when it left one whose PixInsight and
    process group are gone (the record is removed); SessionBusy when one may still run."""
    path = session_record_path()
    if not (path.exists() or path.is_symlink()):
        return ""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        pid, recorded_start = d.get("pid"), d.get("started")
    except (OSError, ValueError, AttributeError):
        raise SessionBusy(
            f"{path.name} is unreadable: cannot tell whether the PixInsight of an earlier "
            "session still runs; not starting. Once you have checked that no PixInsight of an "
            f"earlier session runs, remove {path.name}"
        ) from None
    alive = state(pid, recorded_start)
    if alive == "alive":
        raise SessionBusy(
            f"the PixInsight of an earlier session (pid {pid}) is still running; not starting"
        )
    if alive == "unknown":
        raise SessionBusy(
            f"cannot tell whether the PixInsight of an earlier session (pid {pid}) is still "
            f"running; not starting. Once you have checked that no PixInsight of an earlier "
            f"session runs, remove {path.name}"
        )
    # a pid is not given out again while a process group with that id exists: when another
    # process holds the pid now, that session's group is gone; only when none does can members
    # remain
    if not exists(pid) and group_exists(pid):
        raise SessionBusy(
            f"processes of an earlier session's PixInsight group (pid {pid}) are still "
            "running; not starting"
        )
    path.unlink()
    return f"the record of an earlier session's PixInsight (pid {pid}, ended) was removed"
