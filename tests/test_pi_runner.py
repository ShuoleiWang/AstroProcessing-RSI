"""The runner against a fake PixInsight: a shell script that writes what a real one would."""

import dataclasses
import json
import os
import signal
import stat
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits

from astro_rsi.contracts import PiSession, PiStep
from astro_rsi.pi import isolation
from astro_rsi.pi.config import Config
from astro_rsi.pi.isolation import session_lock
from astro_rsi.pi.runner import run_session

FAKE = """#!/bin/sh
for a in "$@"; do case "$a" in -r=*) S="${a#-r=}";; esac; done
D=$(dirname "$S")
HERE=$(cd "$(dirname "$0")" && pwd)
echo "$$" > "$HERE/pid"
. "$HERE/behaviour.sh"
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRO_RSI_PI_LOCK", str(tmp_path / "pi.lock"))
    monkeypatch.setenv("ASTRO_RSI_STATE_DIR", str(tmp_path / "state"))
    # no PixInsight of anyone else, whatever runs on this machine; tests that want one set it
    monkeypatch.setattr(isolation, "other_pixinsight_pids", lambda: ())
    monkeypatch.setattr(isolation, "OTHERS_POLL_SECONDS", 0.05)
    app = tmp_path / "PI" / "PixInsight.app"
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    exe = macos / "PixInsight"
    exe.write_text(FAKE)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    # macOS assesses a newly written executable on its first exec (0.5-2.6 s measured on an
    # idle machine, more under load); that delay counted against the 5 s session timeout
    # and turned an immediate exit into TIMEOUT. Pay it here, outside any timeout.
    (macos / "behaviour.sh").write_text("exit 0\n")
    subprocess.run([str(exe)], cwd=tmp_path, timeout=120, check=True)
    rc = tmp_path / "rc"
    rc.mkdir()
    (rc / "rc-astro.cfg").write_bytes(b"\x00opaque settings\xff")
    cfg = Config(app, (), (), (), {}, "QE", "W", rc)
    src = tmp_path / "in.fits"
    fits.PrimaryHDU(np.full((4, 6), 0.5, np.float32)).writeto(src)
    out = tmp_path / "out" / "L.fits"
    out.parent.mkdir()
    session = PiSession(
        opens={"L": src},
        steps=(PiStep("pm", "PixelMath", {"expression": "$T"}, "L"),),
        saves={"L": out},
        timeout_seconds=60,  # only the timeout tests use a short budget
    )
    return {"cfg": cfg, "macos": macos, "session": session, "out": out, "tmp": tmp_path}


def behave(env, text: str):
    (env["macos"] / "behaviour.sh").write_text(text)


def record(status="OK", step_status="OK", saves=None) -> dict:
    return {
        "format": 1,
        "status": status,
        "started_ms": time.time() * 1000.0,
        "error": None if status == "OK" else "boom",
        "steps": [
            {
                "id": "wcs:L",
                "status": "OK",
                "seconds": 0.0,
                "console_tail": "",
                "error": None,
                "captured": {"worst_arcsec": "1.2500", "worst_point": "3"},
            },
            {
                "id": "pm",
                "status": step_status,
                "seconds": 0.1,
                "captured": {"k": "v"},
                "console_tail": "tail",
                "error": None if step_status == "OK" else "boom",
            },
        ],
        "saves": saves or {},
    }


def stage(env, data: np.ndarray, recorded_median: float) -> None:
    """A staged output the fake copies to the save target, and a record describing it."""
    staged = env["macos"] / "staged.fits"
    fits.PrimaryHDU(data).writeto(staged)
    rec = record(
        saves={
            "L": {
                "path": str(env["out"]),
                "width": data.shape[-1],
                "height": data.shape[-2],
                "channels": 1,
                "medians": [recorded_median],
                "finite": int(np.isfinite(data).sum()),
            }
        }
    )
    (env["macos"] / "result.json").write_text(json.dumps(rec))
    behave(env, f'cp "$HERE/staged.fits" "{env["out"]}"\ncp "$HERE/result.json" "$D/result.json"\n')


@contextmanager
def interrupt_when_started(env, limit: float = 60.0):
    """SIGINT this process once the fake's behaviour wrote its ``started`` marker (it does
    so after its own setup, so the signal finds the runner waiting on it); gives up after
    ``limit`` seconds without sending. Yields an Event set when the signal was sent."""
    marker = env["macos"] / "started"
    marker.unlink(missing_ok=True)
    sent, stop = threading.Event(), threading.Event()

    def watch():
        deadline = time.monotonic() + limit
        while not stop.is_set() and time.monotonic() < deadline:
            if marker.exists():
                os.kill(os.getpid(), signal.SIGINT)
                sent.set()
                return
            time.sleep(0.02)

    # A process started in the background by a non-interactive shell inherits SIGINT ignored,
    # and Python then never raises KeyboardInterrupt: install the default handler here.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield sent
    finally:
        stop.set()
        thread.join(5.0)
        signal.signal(signal.SIGINT, previous)


def run(env, name="w", **kw):
    return run_session(env["session"], env["tmp"] / name, env["cfg"], **kw)


def test_no_result_file_is_not_started(env, capsys):
    behave(env, "exit 0\n")
    r = run(env)
    assert r.status == "NOT_STARTED" and not r.saved
    assert [s.status for s in r.steps] == ["NOT_STARTED"]
    assert capsys.readouterr().out.count("PixInsight session NOT_STARTED") == 1


def test_timeout_kills_the_process(env):
    behave(env, "exec sleep 30\n")
    r = run_session(
        PiSession(
            env["session"].opens, env["session"].steps, env["session"].saves, timeout_seconds=3
        ),
        env["tmp"] / "w",
        env["cfg"],
    )
    assert r.status == "TIMEOUT" and r.seconds < 15
    pid = int((env["macos"] / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_failed_step_is_failed(env):
    (env["macos"] / "result.json").write_text(json.dumps(record("FAILED", "FAILED")))
    behave(env, 'cp "$HERE/result.json" "$D/result.json"\n')
    r = run(env)
    assert r.status == "FAILED" and "pm" in r.conclusion
    assert r.steps[1].status == "FAILED" and "ERROR: boom" in r.steps[1].console_tail


def test_median_mismatch_is_failed(env):
    data = np.linspace(0, 1, 24, dtype=np.float32).reshape(4, 6)
    stage(env, data, float(np.median(data)) * 1.001)
    r = run(env)
    assert r.status == "FAILED" and "median" in r.conclusion and not r.saved


def test_correct_outputs_are_ok(env, capsys):
    data = np.linspace(0, 1, 24, dtype=np.float32).reshape(4, 6)
    # an even count: either middle sample, or their mean, is accepted
    stage(env, data, float(np.sort(data.ravel())[11]))
    r = run(env)
    assert r.status == "OK", r.conclusion
    assert r.saved == {"L": env["out"]}
    assert [s.id for s in r.steps] == ["wcs:L", "pm"]
    assert r.steps[1].captured == {"k": "v"}
    assert r.wcs_error_arcsec == {"L": 1.25}
    # the record was written before launch, so the number is small or negative, but recorded
    assert r.startup_seconds is not None and abs(r.startup_seconds) < 60
    assert capsys.readouterr().out.strip().splitlines()[-1] == r.conclusion


def test_existing_save_target_is_refused(env):
    env["out"].write_bytes(b"keep")
    behave(env, 'touch "$HERE/launched"\n')
    r = run(env)
    assert r.status == "NOT_STARTED" and env["out"].read_bytes() == b"keep"
    assert not (env["macos"] / "launched").exists()


def test_lock_refuses_overlap(env):
    behave(env, 'touch "$HERE/launched"\n')
    with session_lock():
        r = run(env)
    assert r.status == "NOT_STARTED" and "holds" in r.conclusion
    assert not (env["macos"] / "launched").exists()
    behave(env, 'touch "$HERE/launched"\n')
    run(env, "w2")  # released afterwards
    assert (env["macos"] / "launched").exists()


def test_dry_run_writes_the_script_only(env):
    behave(env, 'touch "$HERE/launched"\n')
    r = run(env, dry_run=True)
    assert r.status == "NOT_STARTED" and (env["tmp"] / "w" / "session.js").is_file()
    assert not (env["macos"] / "launched").exists()
    r2 = run(env)  # the work directory is create-only
    assert r2.status == "NOT_STARTED" and "already exists" in r2.conclusion
    assert "each attempt needs a new session directory" in r2.conclusion


def test_rcastro_settings_restored_after_session(env):
    settings = env["cfg"].rcastro_settings
    before = settings.read_bytes()
    behave(env, f'printf "changed" > "{settings}"\n')
    assert "left as found" not in run(env, "w0").conclusion
    assert settings.read_bytes() == before
    r = run(env)
    assert r.status == "NOT_STARTED"  # the fake wrote no result
    assert settings.read_bytes() == before


def others_seen(monkeypatch, *answers):
    """other_pixinsight_pids answers these in turn, then the last one for ever."""
    left = list(answers)
    monkeypatch.setattr(
        isolation, "other_pixinsight_pids", lambda: left.pop(0) if len(left) > 1 else left[0]
    )


@pytest.mark.parametrize("pids", [(4242, 4243), None], ids=["running", "pgrep silent"])
def test_a_session_does_not_start_beside_another_pixinsight(env, monkeypatch, pids):
    others_seen(monkeypatch, pids)
    settings = env["cfg"].rcastro_settings
    before = settings.read_bytes()
    behave(env, f'printf "changed" > "{settings}"\n')
    t = time.monotonic()
    r = run_session(
        env["session"],
        env["tmp"] / "w",
        dataclasses.replace(env["cfg"], other_pixinsight_wait_seconds=0.3),
    )
    assert 0.3 <= time.monotonic() - t < 10
    assert r.status == "NOT_STARTED" and not env["out"].exists()
    want = "4242, 4243" if pids else "unknown, pgrep did not answer"
    assert f"another PixInsight is running (pid {want}) after waiting 0 s" in r.conclusion
    assert "RC-Astro settings file is shared" in r.conclusion
    assert settings.read_bytes() == before and not (env["tmp"] / "w" / "pixinsight.log").exists()
    assert not (env["tmp"] / "state" / "rcastro-inflight").exists()


def test_interrupt_kills_pixinsight_before_the_lock_and_guard_unwind(env, capsys):
    settings = env["cfg"].rcastro_settings
    before = settings.read_bytes()
    # the "PixInsight" keeps running and rewrites the settings 3 s after it started
    behave(env, f'touch "$HERE/started"\nsleep 3\nprintf "late write" > "{settings}"\nsleep 30\n')
    with interrupt_when_started(env) as sent:
        with pytest.raises(KeyboardInterrupt):
            run(env)
    assert sent.is_set()
    pid = int((env["macos"] / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # gone by the time the interrupt propagated
    time.sleep(3)  # past the moment the fake would have written
    assert settings.read_bytes() == before
    with session_lock(wait_seconds=0):  # released
        pass
    assert "PixInsight session FAILED: interrupted (KeyboardInterrupt)" in capsys.readouterr().out


def test_settings_left_by_an_interrupted_session_are_restored_and_noted(env):
    settings = env["cfg"].rcastro_settings
    before = settings.read_bytes()
    keep = env["tmp"] / "state" / "rcastro-inflight"
    keep.mkdir(parents=True, mode=0o700)
    (keep / "owner").write_text("999999\n")  # no such process
    (keep / "settings.bak").write_bytes(before)
    settings.write_bytes(b"left changed by a killed session")
    behave(env, "exit 0\n")
    r = run(env)
    assert settings.read_bytes() == before
    assert (
        "restored the RC-Astro settings left by an interrupted session (process 999999)"
        in r.conclusion
    )


# --------------------------------------------------------------------------
# Paths in what leaves a session
# --------------------------------------------------------------------------


def test_no_folder_of_any_path_reaches_the_step_results_or_the_conclusion(env):
    folder = env["tmp"] / "My Data" / "星云 α 2026"
    folder.mkdir(parents=True)
    src = folder / "in put.fits"
    fits.PrimaryHDU(np.full((4, 6), 0.5, np.float32)).writeto(src)
    out = folder / "out L.fits"
    session = PiSession(
        {"L": src}, (PiStep("pm", "PixelMath", {"expression": "$T"}, "L"),), {"L": out}, 60
    )
    other = Path.home() / "Some Folder" / "Ünïcode dir" / "x y.xisf"
    rec = record(step_status="FAILED")
    rec["steps"][1]["console_tail"] = (
        f"Reading {src}\nwrote '{out}'\nfile={other}\n"
        f"/private/var/folders/ab/T/π 1/session.js: line 3"
    )
    rec["steps"][1]["error"] = f"input missing: {src}"
    rec["steps"][1]["captured"] = {"file": str(other)}
    (env["macos"] / "result.json").write_text(json.dumps(rec))
    behave(env, 'cp "$HERE/result.json" "$D/result.json"\n')
    r = run_session(session, folder / "w", env["cfg"])
    assert r.status == "FAILED"
    steps = [dataclasses.asdict(s) for s in r.steps]
    text = json.dumps(steps, ensure_ascii=False) + r.conclusion
    for private in (
        str(env["tmp"]),
        str(Path.home()),
        "My Data",
        "星云",
        "Some Folder",
        "Ünïcode",
        "/private",
    ):
        assert private not in text, private
    tail = next(s.console_tail for s in r.steps if s.id == "pm")
    assert (
        "Reading in put.fits" in tail and "wrote 'out L.fits'" in tail and "file=x y.xisf" in tail
    )
    assert "session.js: line 3" in tail and "input missing: in put.fits" in tail


# --------------------------------------------------------------------------
# The session record of a running PixInsight
# --------------------------------------------------------------------------


def test_processes_left_after_a_normal_exit_are_killed(env):
    data = np.linspace(0, 1, 24, dtype=np.float32).reshape(4, 6)
    stage(env, data, float(np.sort(data.ravel())[11]))
    behave(
        env,
        (env["macos"] / "behaviour.sh").read_text()
        + 'sleep 30 &\necho "$!" > "$HERE/child"\nexit 0\n',
    )
    r = run(env)
    child = int((env["macos"] / "child").read_text())
    assert r.status == "OK" and "left behind were killed" in r.conclusion
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)
    assert not isolation.session_record_path().exists()


# --------------------------------------------------------------------------
# Refusals before anything is launched or written
# --------------------------------------------------------------------------


def refused(env, session, name="w"):
    """Run ``session`` against a fake that leaves a marker when launched; the result."""
    behave(env, 'touch "$HERE/launched"\nexit 0\n')
    r = run_session(session, env["tmp"] / name, env["cfg"])
    assert r.status == "NOT_STARTED", r.conclusion
    assert not (env["macos"] / "launched").exists()
    return r


@pytest.mark.parametrize("name", ["L.tif", "L.fits.bak", "L"])
def test_a_save_that_is_not_a_fits_file_is_refused(env, name):
    session = dataclasses.replace(env["session"], saves={"L": env["out"].with_name(name)})
    r = refused(env, session)
    assert f"save target of L is not a .fits or .fit file: {name};" in r.conclusion
    assert not env["out"].with_name(name).exists()


# --------------------------------------------------------------------------
# SIGTERM and SIGHUP
# --------------------------------------------------------------------------

CHILD = """
import json, sys
from pathlib import Path
from astro_rsi.contracts import PiSession, PiStep
from astro_rsi.pi import isolation
from astro_rsi.pi.config import Config
from astro_rsi.pi.runner import run_session
a = json.loads(sys.argv[1])
isolation.other_pixinsight_pids = lambda: ()
isolation.OTHERS_POLL_SECONDS = 0.05
cfg = Config(Path(a["app"]), (), (), (), {}, "QE", "W", Path(a["rc"]))
step = PiStep("pm", "PixelMath", {"expression": "$T"}, "L")
session = PiSession({"L": Path(a["src"])}, (step,), {"L": Path(a["out"])}, 60)
run_session(session, Path(a["work"]), cfg)
print("run_session returned", flush=True)
"""


def test_sigterm_ends_a_session_like_an_interrupt(env):
    settings = env["cfg"].rcastro_settings
    before = settings.read_bytes()
    started = env["macos"] / "started"
    behave(env, f'printf "changed" > "{settings}"\ntouch "$HERE/started"\nexec sleep 30\n')
    cfg, session = env["cfg"], env["session"]
    args = {
        "app": str(cfg.pixinsight_app),
        "rc": str(cfg.rcastro_settings.parent),
        "src": str(session.opens["L"]),
        "out": str(env["out"]),
        "work": str(env["tmp"] / "w"),
    }
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD, json.dumps(args)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 60
        while not started.exists() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), "the fake PixInsight did not start within 60 s"
        child.send_signal(signal.SIGTERM)
        out, err = child.communicate(timeout=60)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=30)
        fake = env["macos"] / "pid"
        if fake.exists():
            try:
                os.killpg(int(fake.read_text()), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    lines = out.strip().splitlines()
    assert child.returncode == 128 + signal.SIGTERM, (child.returncode, out, err)
    assert lines[-1].startswith(
        "PixInsight session FAILED: interrupted (SignalExit); PixInsight ended"
    ), out
    assert sum(1 for line in lines if line.startswith("PixInsight session")) == 1
    with pytest.raises(ProcessLookupError):
        os.kill(int((env["macos"] / "pid").read_text()), 0)
    assert settings.read_bytes() == before
