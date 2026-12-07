"""The receipt's canonical form and its id."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from astro_rsi.receipt import canonical, receipt_id, write_receipt


def test_a_receipt_is_canonical_and_its_id_ignores_only_the_wall_times(tmp_path):
    body = {
        "value": np.float32(1.5),
        "not_measured": float("nan"),
        "file": Path("/some/folder/master.fits"),
        "stages": [{"name": "gates", "seconds": 0.9}],
        "seconds": {"total": 3.2},
    }
    first = write_receipt(tmp_path / "first.json", body)

    raw = (tmp_path / "first.json").read_bytes()
    assert raw == canonical(first) + b"\n"
    assert json.loads(raw) == first
    assert first["format"] == 1 and first["receiptId"] == receipt_id(first)
    assert first["value"] == 1.5 and first["not_measured"] is None
    assert first["file"] == "master.fits"  # a name, never a folder

    slower = {**body, "stages": [{"name": "gates", "seconds": 7.0}], "seconds": {"total": 9.9}}
    assert write_receipt(tmp_path / "slower.json", slower)["receiptId"] == first["receiptId"]
    changed = write_receipt(tmp_path / "changed.json", {**body, "value": 1.6})
    assert changed["receiptId"] != first["receiptId"]

    with pytest.raises(FileExistsError):
        write_receipt(tmp_path / "first.json", body)
    assert (tmp_path / "first.json").read_bytes() == raw
