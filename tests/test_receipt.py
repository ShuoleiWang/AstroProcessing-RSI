"""The receipt's canonical form and its id."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from astro_rsi.receipt import (
    ReceiptError,
    canonical,
    file_entry,
    receipt_id,
    verify_folder,
    write_receipt,
)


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


def test_a_folder_verifies_until_a_file_or_the_receipt_changes(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "candidate.tif").write_bytes(b"pixels")
    (folder / "review.md").write_text("# Review\n")
    outputs = [file_entry(p) for p in sorted(folder.iterdir())]
    written = write_receipt(folder / "receipt.json", {"outputs": outputs})

    (folder / ".DS_Store").write_bytes(b"not part of a run")
    assert verify_folder(folder) == written

    (folder / "extra.txt").write_text("added later")
    with pytest.raises(ReceiptError, match="extra.txt: in the folder, not recorded"):
        verify_folder(folder)
    (folder / "extra.txt").unlink()

    (folder / "candidate.tif").write_bytes(b"pixelz")
    with pytest.raises(ReceiptError, match="candidate.tif: size or SHA-256 differs"):
        verify_folder(folder)
    (folder / "candidate.tif").unlink()
    with pytest.raises(ReceiptError, match="candidate.tif: recorded in the receipt, missing"):
        verify_folder(folder)
    (folder / "candidate.tif").write_bytes(b"pixels")

    edited = {**written, "outputs": []}
    (folder / "receipt.json").write_bytes(canonical(edited) + b"\n")
    with pytest.raises(ReceiptError, match="receiptId does not match"):
        verify_folder(folder)
    (folder / "receipt.json").write_text(json.dumps(written, indent=2))
    with pytest.raises(ReceiptError, match="not in the canonical form"):
        verify_folder(folder)
