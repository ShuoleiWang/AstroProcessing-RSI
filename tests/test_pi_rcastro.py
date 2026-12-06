"""The RC-Astro settings guard: copy, restore, recovery after a kill, and refusals."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from astro_rsi.pi.process import start_time
from astro_rsi.pi.rcastro import (
    RcAstroBusy,
    RcAstroRestoreError,
    rcastro_guard,
)

SECRET = b"licence-key-0123 someone@example.org \x00\xff"


@pytest.fixture
def private_tmp(tmp_path, monkeypatch):
    """The state directory; the in-flight copy lives in its rcastro-inflight/."""
    t = tmp_path / "t"
    t.mkdir()
    monkeypatch.setenv("ASTRO_RSI_STATE_DIR", str(t))
    return t


def test_changed_bytes_are_restored_and_copy_removed(tmp_path, private_tmp):
    f = tmp_path / "rc-astro.cfg"
    f.write_bytes(SECRET)
    with rcastro_guard(f):
        copies = list(private_tmp.iterdir())
        assert len(copies) == 1 and (copies[0].stat().st_mode & 0o777) == 0o700
        assert ((copies[0] / "settings.bak").stat().st_mode & 0o777) == 0o600
        f.write_bytes(b"other values of the same length!!!!!")
    assert f.read_bytes() == SECRET
    assert list(private_tmp.iterdir()) == []


def test_unchanged_and_deleted_files(tmp_path, private_tmp):
    f = tmp_path / "rc-astro.cfg"
    f.write_bytes(SECRET)
    with rcastro_guard(f):
        pass
    assert f.read_bytes() == SECRET
    with rcastro_guard(f):
        f.unlink()
    assert f.read_bytes() == SECRET
    assert list(private_tmp.iterdir()) == []


def test_absent_file_is_left_alone(tmp_path, private_tmp):
    f = tmp_path / "rc-astro.cfg"
    with rcastro_guard(f):
        pass
    assert not f.exists()


def test_restore_failure_keeps_the_copy_and_names_only_its_path(tmp_path, private_tmp):
    d = tmp_path / "rc"
    d.mkdir()
    f = d / "rc-astro.cfg"
    f.write_bytes(SECRET)
    with pytest.raises(RcAstroRestoreError) as err:
        with rcastro_guard(f):
            f.write_bytes(b"changed")
            d.chmod(0o500)  # the folder no longer takes the staged restore file
    d.chmod(0o700)
    message = str(err.value)
    copy = Path(message.rsplit(" ", 1)[-1])
    assert copy.is_file() and copy.read_bytes() == SECRET
    assert "licence" not in message and "example.org" not in message


def test_copy_left_by_a_killed_process_is_restored_by_the_next_guard(tmp_path, private_tmp):
    f = tmp_path / "rc-astro.cfg"
    f.write_bytes(SECRET)
    code = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from astro_rsi.pi.rcastro import rcastro_guard\n"
        "f = Path(sys.argv[1])\n"
        "with rcastro_guard(f):\n"
        "    f.write_bytes(b'changed by the session')\n"
        "    print('in', flush=True)\n"
        "    time.sleep(60)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code, str(f)],
        stdout=subprocess.PIPE,
        env={**os.environ, "ASTRO_RSI_STATE_DIR": str(private_tmp)},
    )
    assert proc.stdout.readline().strip() == b"in"
    proc.send_signal(signal.SIGKILL)
    proc.wait(timeout=30)
    assert f.read_bytes() == b"changed by the session"  # the killed guard could not restore
    with rcastro_guard(f) as note:
        assert f.read_bytes() == SECRET  # restored before this guard took its own copy
        assert f"process {proc.pid}" in note and "interrupted session" in note
        f.write_bytes(b"changed again")
    assert f.read_bytes() == SECRET
    assert list(private_tmp.iterdir()) == []


def test_a_copy_of_a_running_owner_refuses_and_is_left_untouched(tmp_path, private_tmp):
    f = tmp_path / "rc-astro.cfg"
    f.write_bytes(SECRET)
    owner = subprocess.Popen(["sleep", "30"])
    try:
        keep = _inflight(private_tmp, f"{owner.pid} {start_of(owner.pid):.0f}\n", b"older bytes")
        with pytest.raises(RcAstroBusy, match=f"copy of running process {owner.pid}"):
            with rcastro_guard(f):
                pytest.fail("the block must not run")
        assert f.read_bytes() == SECRET and (keep / "settings.bak").read_bytes() == b"older bytes"
    finally:
        owner.kill()
        owner.wait()


def _inflight(private_tmp: Path, owner: str, backup: bytes) -> Path:
    keep = private_tmp / "rcastro-inflight"
    keep.mkdir(mode=0o700)
    (keep / "owner").write_text(owner)
    (keep / "settings.bak").write_bytes(backup)
    return keep


def start_of(pid: int) -> float:
    """The start time of process ``pid``, waiting up to 5 s for ps to list it."""
    for _ in range(50):
        start = start_time(pid)
        if start is not None:
            return start
        time.sleep(0.1)
    raise AssertionError(f"no start time for {pid}")
