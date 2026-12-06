"""The ranges a gate's values are judged against.

`UNIVERSAL_RANGES` hold for every picture, whatever its subject. Everything
else is taste and depends on the subject, so it comes from the author:
`load_ranges` reads a JSON file of the ranges an author accepts,

    {"sky_level": {"low": 0.06, "high": 0.14, "unit": "display"}}

keyed by result id (`gates.result_ids`). An author's range for an id replaces
the universal one.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..contracts import Range
from .base import result_ids

UNIVERSAL_RANGES: dict[str, Range] = {
    # no crushed shadow: no connected area at the bottom of the display range
    "black_clip": Range(None, 0.0, "fraction"),
    # the darkest 0.1 % of the pixels stays above this level: a soft floor must not hide clipping
    "black_clip:p0.1": Range(0.01, None, "display"),
    # nothing but star cores burnt to white
    "white_clip": Range(None, 0.0, "fraction"),
}

RANGE_KEYS = ("low", "high", "unit")


class RangesError(ValueError):
    """The ranges file is not valid; the message names the entry."""


def _bound(where: str, value: Any) -> float | None:
    """One bound of a range: a finite number, or None for an open side."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RangesError(f"{where}: must be a finite number or null")
    return float(value)


def _range(where: str, value: Any) -> Range:
    """One entry of a ranges file as a `Range`; ``where`` names the entry in errors."""
    if not isinstance(value, dict):
        raise RangesError(f"{where}: a range is an object with low, high and unit")
    unknown = sorted(set(value) - set(RANGE_KEYS))
    if unknown:
        raise RangesError(f"{where}: unknown key '{unknown[0]}' (allowed: {', '.join(RANGE_KEYS)})")
    low, high = _bound(f"{where}.low", value.get("low")), _bound(f"{where}.high", value.get("high"))
    if low is None and high is None:
        raise RangesError(f"{where}: give low, high or both")
    if low is not None and high is not None and low > high:
        raise RangesError(f"{where}: low {low:g} above high {high:g}")
    unit = value.get("unit", "")
    if not isinstance(unit, str):
        raise RangesError(f"{where}.unit: must be a string")
    return Range(low, high, unit)


def load_ranges(path: str | Path) -> dict[str, Range]:
    """The universal ranges with the author's ranges from ``path`` laid over them."""
    file = Path(path)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RangesError(f"ranges file not found: {file.name}") from None
    except json.JSONDecodeError as exc:
        raise RangesError(f"{file.name}: not valid JSON ({exc.msg} at line {exc.lineno})") from None
    if not isinstance(data, dict):
        raise RangesError(f"{file.name}: must be an object of result id -> range")
    known = result_ids()
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise RangesError(
            f"{file.name}: '{unknown[0]}' is not a result id of any gate "
            f"(known: {', '.join(known)})"
        )
    author = {key: _range(f"{file.name}: {key}", value) for key, value in data.items()}
    return {**UNIVERSAL_RANGES, **author}
