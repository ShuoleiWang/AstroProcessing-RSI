"""Whether a recorded process is still the one that is running: its pid and its start time.

A process is told apart from a later one that reuses its pid by its start time, read from
``ps`` under ``LC_ALL=C TZ=UTC`` as epoch seconds, so every locale and timezone reads the
same number. When that cannot be read, the answer is "cannot tell", never "dead".

`signals_deferred` holds SIGINT, SIGTERM and SIGHUP while something that must finish runs.
"""

from __future__ import annotations

import calendar
import os
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

State = Literal["alive", "dead", "unknown"]
START_TOLERANCE_SECONDS = 1.0
DEFERRED_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def start_time(pid: int) -> float | None:
    """Start time of process ``pid`` in epoch seconds (whole seconds); None when it cannot be
    read within 5 s or there is no such process."""
    try:
        out = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(int(pid))],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            env={**os.environ, "LC_ALL": "C", "LANG": "C", "TZ": "UTC"},
        ).stdout.strip()
        return float(calendar.timegm(time.strptime(" ".join(out.split()), "%a %b %d %H:%M:%S %Y")))
    except (OSError, subprocess.SubprocessError, ValueError, OverflowError):
        return None


def exists(pid: int) -> bool:
    """Whether a process ``pid`` exists (also one of another user)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def state(pid: object, recorded_start: object) -> State:
    """Whether the recorded process still runs: "alive" when ``pid`` runs and started at
    ``recorded_start`` (epoch seconds), "dead" when no process has that pid or the one that has
    it started at another time, "unknown" when the record is not a pid and a number or the
    running process's start time cannot be read."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return "unknown"
    if not exists(pid):
        return "dead"
    if isinstance(recorded_start, bool) or not isinstance(recorded_start, (int, float)):
        return "unknown"
    now = start_time(pid)
    if now is None:
        return "dead" if not exists(pid) else "unknown"
    return "alive" if abs(now - float(recorded_start)) <= START_TOLERANCE_SECONDS else "dead"


@contextmanager
def signals_deferred() -> Iterator[list[int]]:
    """SIGINT, SIGTERM and SIGHUP are noted instead of handled inside the block, so none can cut
    short what must finish (starting PixInsight and recording it, putting settings back); the
    caller delivers them afterwards with `deliver`. Only the main thread can set a handler: in
    another thread nothing changes (signals are delivered to the main thread anyway)."""
    noted: list[int] = []
    if threading.current_thread() is not threading.main_thread():
        yield noted
        return
    previous = {
        sig: signal.signal(sig, lambda signum, frame: noted.append(signum))
        for sig in DEFERRED_SIGNALS
    }
    try:
        yield noted
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def deliver(noted: list[int]) -> None:
    """Raise the signals `signals_deferred` noted, once each, to the handlers now in place."""
    for signum in dict.fromkeys(noted):
        signal.raise_signal(signum)
