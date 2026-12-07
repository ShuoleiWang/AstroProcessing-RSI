"""Defect gates: they can veto, they cannot approve.

A gate measures one kind of defect on a display image and returns numbers.
`run_gates` judges each number against a range: outside it is a veto, inside
it is no veto, and that is all a gate can say. One gate per module, run in the
order of `GATE_MODULES`.
"""

from __future__ import annotations

import importlib

from .base import (
    DisplayImage,
    Measure,
    display_shape,
    gate_table,
    judge,
    load_display,
    measure_all,
    read_plane,
    register,
    registered,
    result_ids,
    run_gates,
)
from .ranges import UNIVERSAL_RANGES, RangesError, load_ranges

GATE_MODULES = (
    "sky_level",
    "black_clip",
    "white_clip",
    "empty_frame",
    "sky_neutrality",
    "sky_mottle",
    "star_saturation",
    "green_stars",
    "texture",
)

# Importing a gate module registers its gate; the order of import is the order the gates run.
for _name in GATE_MODULES:
    importlib.import_module(f"{__name__}.{_name}")

__all__ = [
    "GATE_MODULES",
    "UNIVERSAL_RANGES",
    "DisplayImage",
    "Measure",
    "RangesError",
    "display_shape",
    "gate_table",
    "judge",
    "load_display",
    "load_ranges",
    "measure_all",
    "read_plane",
    "register",
    "registered",
    "result_ids",
    "run_gates",
]
