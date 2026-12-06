"""The session lock can queue for a bounded time instead of refusing at once."""

from __future__ import annotations

import threading
import time

import pytest

from astro_rsi.pi import isolation


def test_busy_lock_refuses_at_once_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("ASTRO_RSI_LOCK_WAIT", raising=False)
    lock = tmp_path / "lock"
    with isolation.session_lock(lock):
        t0 = time.monotonic()
        with pytest.raises(isolation.LockBusy):
            with isolation.session_lock(lock):
                pass
        assert time.monotonic() - t0 < 1.0


def test_queued_session_runs_when_the_lock_frees(tmp_path, monkeypatch):
    monkeypatch.setattr(isolation, "LOCK_POLL_SECONDS", 0.05)
    lock = tmp_path / "lock"
    order: list[str] = []

    def holder():
        with isolation.session_lock(lock):
            order.append("first in")
            time.sleep(0.4)
            order.append("first out")

    thread = threading.Thread(target=holder)
    thread.start()
    time.sleep(0.1)
    with isolation.session_lock(lock, wait_seconds=5):
        order.append("second in")
    thread.join()
    assert order == ["first in", "first out", "second in"]
