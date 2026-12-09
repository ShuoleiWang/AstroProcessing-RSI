"""The run: masters to a published folder with a candidate, its gate values and a receipt.

    masters ──► conditions ──► candidate ──► gates ──► review + receipt ──► publish

Everything is written into a staging folder beside the output, and that folder is
renamed into place last: the output either holds a whole, recorded run or does not
exist. A run that fails or is interrupted removes its staging folder.

In this version the candidate is a starting point: the masters as they are, each from
its own sky through one tone curve (`stretch`). No PixInsight process runs yet.
"""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import numpy as np

from . import __version__
from .conditions import measure_conditions
from .contracts import Channel, Conditions, GateResult, Handoff, Range
from .gates import gate_table, load_display, run_gates
from .pixels import read_fits, write_tiff16
from .preflight import preflight
from .receipt import RECEIPT_NAME, file_entry, write_receipt
from .stretch import FLOOR, Stretch, apply_stretch, fit_stretch

STAGING_SUFFIX = ".astro-rsi-staging"
CANDIDATE_NAME = "candidate.tif"
VALID_NAME = "valid.npy"
REVIEW_NAME = "review.md"
SKY_DISPLAY = 0.10  # where the starting-point curve puts the sky
LIBRARIES = ("numpy", "scipy", "astropy", "sep", "tifffile")  # versions the receipt records
_RENAME_EXCL = 0x00000004  # <sys/stdio.h>: fail when the destination exists


class RunRefused(ValueError):
    """The run cannot start as asked; nothing was written."""


@dataclass(frozen=True)
class Candidate:
    """What the receipt records of the candidate."""

    file: str
    channels: tuple[str, ...]  # the masters it was formed from, in the order of its planes
    not_used: tuple[str, ...]
    stretch: Stretch
    no_data_pixels: int


@dataclass(frozen=True)
class RunResult:
    output: Path
    receipt_id: str
    gates: tuple[GateResult, ...]


# --------------------------------------------------------------------------
# Before anything is written
# --------------------------------------------------------------------------


def check_output(masters: Path, output: Path) -> Path:
    """The staging folder for ``output``; RunRefused when the run may not write there."""
    staging = output.with_name(output.name + STAGING_SUFFIX)
    if output.exists() or output.is_symlink():
        raise RunRefused(f"{output.name} exists: outputs are create-only, choose a new folder")
    if staging.exists() or staging.is_symlink():
        raise RunRefused(
            f"{staging.name} exists: another run is writing it, or a killed run left it; "
            "remove it once you know which"
        )
    if not output.parent.is_dir():
        raise RunRefused(f"no folder for {output.name}: create {output.parent.name} first")
    if output.resolve().is_relative_to(masters.resolve()):
        raise RunRefused("the output must not lie inside the masters' folder (read-only)")
    return staging


def candidate_channels(handoff: Handoff) -> tuple[tuple[Channel, ...], tuple[str, ...]]:
    """(the channels the candidate is formed from, the names of the others).

    Red, green and blue masters give a colour picture; without all three, the luminance
    master, or the only master there is, gives a grey one. Any other set is refused.
    """
    by_role: dict[str, Channel] = {}
    for c in handoff.channels:
        by_role.setdefault(c.role, c)
    if all(role in by_role for role in ("red", "green", "blue")):
        chosen = tuple(by_role[role] for role in ("red", "green", "blue"))
    elif "luminance" in by_role:
        chosen = (by_role["luminance"],)
    elif len(handoff.channels) == 1:
        chosen = handoff.channels
    else:
        names = ", ".join(c.name for c in handoff.channels)
        raise RunRefused(
            f"no candidate is formed from the channels {names} in this version: it takes "
            "red, green and blue masters, a luminance master, or a single master"
        )
    if len(chosen) > 1 and not handoff.same_grid:
        raise RunRefused("the masters are not on one grid, so they do not form one picture")
    return chosen, tuple(c.name for c in handoff.channels if c not in chosen)


# --------------------------------------------------------------------------
# The stages
# --------------------------------------------------------------------------


def render_candidate(
    channels: Sequence[Channel], not_used: Sequence[str], conditions: Conditions, staging: Path
) -> tuple[Candidate, np.ndarray | None]:
    """Write the candidate into ``staging``; returns its record and, when some pixel holds
    no data, the mask of the pixels that do (written beside it)."""
    planes = [read_fits(c.path)[0] for c in channels]
    valid = np.ones(planes[0].shape, bool)
    for plane in planes:  # a mosaic canvas is filled with 0 outside its coverage
        valid &= np.isfinite(plane) & (plane != 0.0)
    if not valid.any():
        raise ValueError("no pixel holds data in every channel of the candidate")
    measured = {c.name: c for c in conditions.channels}
    stretch = fit_stretch(
        [measured[c.name].sky_level_adu for c in channels],
        [measured[c.name].sky_noise_adu for c in channels],
        [float(plane[valid].max()) for plane in planes],
        SKY_DISPLAY,
    )
    display = np.empty((*valid.shape, len(planes)), np.float32)
    for i, (plane, shadows) in enumerate(zip(planes, stretch.shadows, strict=True)):
        display[..., i] = apply_stretch(plane, shadows, stretch)
    display[~valid] = FLOOR
    write_tiff16(staging / CANDIDATE_NAME, display if len(planes) == 3 else display[..., 0])
    whole = bool(valid.all())
    if not whole:
        np.save(staging / VALID_NAME, valid)
    record = Candidate(
        file=CANDIDATE_NAME,
        channels=tuple(c.name for c in channels),
        not_used=tuple(not_used),
        stretch=stretch,
        no_data_pixels=int(valid.size - np.count_nonzero(valid)),
    )
    return record, None if whole else valid


def review_sheet(
    handoff: Handoff, conditions: Conditions, candidate: Candidate, results: Sequence[GateResult]
) -> str:
    """The sheet a person reads beside the candidate: what the masters are, how the
    candidate was formed, and what the gates measured."""
    report = preflight(handoff, conditions)
    stretch, names = candidate.stretch, candidate.channels
    not_used = ", ".join(candidate.not_used)
    formed = [
        f"- Channels: {', '.join(names)}"
        + (" as red, green and blue" if len(names) == 3 else ", a grey picture")
        + (f"; measured but not used: {not_used}." if not_used else "."),
        "- Each channel starts from its own sky: shadows at "
        + ", ".join(f"{n} {low:.6g}" for n, low in zip(names, stretch.shadows, strict=True))
        + " ADU, the channel's sky less six sigmas of the noisiest channel.",
        f"- One curve for every channel from there: white {stretch.span:.6g} ADU above the "
        f"shadows (the largest value in the data), midtones balance {stretch.midtones:.4g}, "
        f"which puts the sky on {stretch.sky_display:g}.",
        "- The sky is therefore neutral; the channels' gains are untouched, so the colours "
        "are not calibrated.",
    ]
    if candidate.no_data_pixels:
        formed.append(
            f"- {candidate.no_data_pixels} pixels hold no data in at least one channel: "
            f"they are written at the floor and excluded from the gates (`{VALID_NAME}`)."
        )
    vetoes = [r.gate for r in results if r.verdict == "VETO"]
    lines = [
        "# Review",
        "",
        "**Read this first.**",
        "",
        "- The candidate is a starting point, not a finished picture: the linear masters as "
        "they are, each from its own sky through one tone curve. Nothing was calibrated, "
        "sharpened, denoised or changed locally.",
        "- A gate table without a veto is not approval. Gates find the defects they are built "
        "for; whether the picture is good is its author's verdict.",
        "",
        f"`{RECEIPT_NAME}` beside this file records every number here and the SHA-256 of "
        "every file of the run.",
        "",
        "## The masters",
        "",
        *report.lines,
        "",
        "Warnings:",
        "",
        *([f"- {w}" for w in report.warnings] or ["- none"]),
        "",
        f"## How `{CANDIDATE_NAME}` was formed",
        "",
        *formed,
        "",
        "## Gate table",
        "",
        f"Vetoes: {', '.join(vetoes)}." if vetoes else "No veto.",
        "",
        *gate_table(results),
        "",
        "NO_RANGE is a value with no range to judge it against, NOT_MEASURED is no value: "
        "neither is a pass.",
    ]
    return "\n".join(lines) + "\n"


def publish(staging: Path, output: Path) -> None:
    """Rename ``staging`` to ``output`` without replacing anything; FileExistsError when
    something appeared there during the run."""
    exists = FileExistsError(f"{output.name} appeared during the run: outputs are create-only")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renamex_np(os.fsencode(staging), os.fsencode(output), _RENAME_EXCL) == 0:
        return
    error = ctypes.get_errno()
    if error == errno.EEXIST:
        raise exists
    if error != errno.ENOTSUP:
        raise OSError(error, os.strerror(error), output.name)
    if output.exists() or output.is_symlink():  # no exclusive rename here, such as on exFAT
        raise exists
    os.rename(staging, output)


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------


def run(
    handoff: Handoff,
    output: Path,
    ranges: Mapping[str, Range],
    *,
    log: Callable[[str], None] = print,
) -> RunResult:
    """Publish ``output`` (a new folder) from the masters of ``handoff``, with every gate
    value judged against ``ranges``. RunRefused before anything is written; any other
    error after the staging folder was removed."""
    output = Path(output).absolute()
    staging = check_output(handoff.root, output)
    channels, not_used = candidate_channels(handoff)
    seconds: dict[str, float] = {}
    started = time.monotonic()

    def lap(stage: str) -> None:
        seconds[stage] = round(time.monotonic() - started - sum(seconds.values()), 2)

    conditions = measure_conditions(handoff)
    lap("conditions")
    log(f"masters: {len(conditions.channels)} channel(s) measured ({conditions.channel_set})")
    staging.mkdir()
    try:
        candidate, valid = render_candidate(channels, not_used, conditions, staging)
        lap("candidate")
        log(f"candidate: {', '.join(c.name for c in channels)} through one tone curve")
        image = load_display(staging / CANDIDATE_NAME, conditions.pixel_scale_arcsec, valid=valid)
        results = run_gates(image, ranges)
        lap("gates")
        log("\n".join(gate_table(results)))
        sheet = review_sheet(handoff, conditions, candidate, results)
        (staging / REVIEW_NAME).write_text(sheet, encoding="utf-8")
        receipt = write_receipt(
            staging / RECEIPT_NAME,
            {
                "tool": {"name": "astro-rsi", "version": __version__},
                "software": {name: version(name) for name in LIBRARIES},
                "masters": {
                    "folder": handoff.root.name,
                    "engine_receipt": handoff.receipt_id,
                    "verified": handoff.masters_verified,
                    "target": handoff.target,
                    "files": [{"channel": c.name, **file_entry(c.path)} for c in handoff.channels],
                },
                "conditions": conditions,
                "candidate": candidate,
                "ranges": ranges,
                "gates": results,
                "outputs": [file_entry(p) for p in sorted(staging.iterdir())],
                "seconds": seconds,
            },
        )
        publish(staging, output)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return RunResult(output, receipt["receiptId"], results)
