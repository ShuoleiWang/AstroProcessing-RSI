"""The run receipt: canonical JSON whose ``receiptId`` is the SHA-256 of its own body.

Canonical form: keys sorted, separators ``(",", ":")``, ASCII only, one newline at the
end. A number that is not finite is written as ``null`` (not measured); a path is
written as its file name, never with its folder.

The id is computed over the body without ``receiptId`` and without the wall times,
which are recorded under keys named ``seconds`` and stay in the file: two runs of the
same masters by the same version have the same id. `verify_folder` checks a published
folder against its receipt.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

RECEIPT_FORMAT = 1
RECEIPT_NAME = "receipt.json"
_OUTSIDE_THE_ID = "seconds"  # wall times, at any depth


def _plain(value: Any) -> Any:
    """A JSON-ready copy of ``value``; TypeError for a type a receipt cannot hold."""
    if is_dataclass(value) and not isinstance(value, type):
        return _plain(asdict(value))
    if isinstance(value, Path):
        return value.name
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if hasattr(value, "item"):  # a NumPy scalar
        return _plain(value.item())
    raise TypeError(f"a receipt cannot hold a {type(value).__name__}")


def canonical(obj: Any) -> bytes:
    """``obj`` in the canonical form, without the newline."""
    text = json.dumps(_plain(obj), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return text.encode("ascii")


def _without_wall_times(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_wall_times(v) for k, v in value.items() if k != _OUTSIDE_THE_ID}
    if isinstance(value, list):
        return [_without_wall_times(v) for v in value]
    return value


def receipt_id(body: Mapping[str, Any]) -> str:
    """``sha256:<hex>`` of ``body`` without its ``receiptId`` and its wall times."""
    content = _without_wall_times({k: v for k, v in _plain(body).items() if k != "receiptId"})
    return "sha256:" + hashlib.sha256(canonical(content)).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_entry(path: Path) -> dict[str, object]:
    """How a receipt records a file: its name, SHA-256 and size."""
    path = Path(path)
    return {"name": path.name, "sha256": sha256_file(path), "bytes": path.stat().st_size}


def write_receipt(path: Path, body: Mapping[str, Any]) -> dict[str, Any]:
    """Write ``body`` with ``format`` and its ``receiptId`` as a new file; returns what was
    written. FileExistsError when ``path`` exists."""
    receipt = _plain({**body, "format": RECEIPT_FORMAT})
    receipt["receiptId"] = receipt_id(receipt)
    with open(path, "xb") as fh:
        fh.write(canonical(receipt) + b"\n")
    return receipt


class ReceiptError(ValueError):
    """A folder is not as its receipt records; the message names what differs."""


def verify_folder(folder: Path) -> dict[str, Any]:
    """The receipt of a published folder, after checking that it is intact (canonical form,
    its own id) and that the folder holds exactly the files it records, each with the
    recorded size and SHA-256. Files whose names start with a dot are not part of a run.
    ReceiptError names the first difference."""
    folder = Path(folder)
    try:
        raw = (folder / RECEIPT_NAME).read_bytes()
        receipt = json.loads(raw)
    except (OSError, ValueError):
        raise ReceiptError(f"{folder.name}: no readable {RECEIPT_NAME}") from None
    if not isinstance(receipt, dict) or raw != canonical(receipt) + b"\n":
        raise ReceiptError(f"{RECEIPT_NAME}: not in the canonical form")
    if receipt.get("receiptId") != receipt_id(receipt):
        raise ReceiptError(f"{RECEIPT_NAME}: its receiptId does not match its content")
    recorded = {entry["name"]: entry for entry in receipt.get("outputs", [])}
    present = {p.name for p in folder.iterdir() if not p.name.startswith(".")} - {RECEIPT_NAME}
    for name in sorted(recorded.keys() | present):
        if name not in present:
            raise ReceiptError(f"{name}: recorded in the receipt, missing from the folder")
        if name not in recorded:
            raise ReceiptError(f"{name}: in the folder, not recorded in the receipt")
        if file_entry(folder / name) != recorded[name]:
            raise ReceiptError(f"{name}: size or SHA-256 differs from the receipt")
    return receipt
