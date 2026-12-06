"""Read back what a session's script left: the result file it recorded and every file it saved.

A result file counts only when it decodes and holds the format this package renders
(`script.RESULT_FORMAT`); a saved file counts only when it is 32-bit float with the shape, the
finite-sample count and the channel medians the script recorded.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
from astropy.io import fits

from ..contracts import PiSession, PiStepResult
from .paths import scrub_paths
from .script import RESULT_FORMAT, WCS_STEP_PREFIX

MEDIAN_RTOL = 1e-6


def read_record(path: Path) -> object:
    """The decoded result file, None when absent, or the string "unreadable"."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "unreadable"


def format_error(record: object) -> str | None:
    """Why a decoded result file is not one this package reads, or None (also for a record that
    is absent or unreadable, which the caller reports itself)."""
    if not isinstance(record, dict) or record.get("format") == RESULT_FORMAT:
        return None
    return f"result file format {record.get('format')!r} is not {RESULT_FORMAT}"


def _trusted(record: object) -> dict | None:
    """``record`` when it is a decoded result file of the format this package reads."""
    return record if isinstance(record, dict) and format_error(record) is None else None


def step_results(
    session: PiSession, record: object, *, timed_out: bool = False
) -> list[PiStepResult]:
    """One result per step: as the result file ``record`` (from `read_record`) recorded it,
    paths reduced to file names, and NOT_STARTED for the steps it does not hold. A record that
    is absent, unreadable or of another format holds none."""
    done = {}
    out: list[PiStepResult] = []
    known = (*session.opens.values(), *session.saves.values())
    for s in (_trusted(record) or {}).get("steps", []):
        status = s.get("status")
        if status not in ("OK", "FAILED"):  # RUNNING: the instance stopped mid-step
            status = "TIMEOUT" if timed_out else "FAILED"
        tail = s.get("console_tail") or ""
        if s.get("error"):
            tail = f"{tail}\nERROR: {s['error']}".lstrip()
        r = PiStepResult(
            s["id"],
            status,
            float(s.get("seconds") or 0.0),
            {str(k): scrub_paths(str(v), known) for k, v in (s.get("captured") or {}).items()},
            scrub_paths(tail, known),
        )
        done[r.id] = r
        out.append(r)
    out += [
        PiStepResult(s.id, "NOT_STARTED", 0.0, {}, "") for s in session.steps if s.id not in done
    ]
    return out


def versions(record: object) -> dict[str, str]:
    """ "PixInsight" -> version-build and each RC-Astro module that ran -> its version, from
    the result file."""
    record = _trusted(record)
    if record is None:
        return {}
    out = {}
    if isinstance(record.get("pixinsight"), str):
        out["PixInsight"] = record["pixinsight"]
    modules = record.get("modules")
    if isinstance(modules, dict):
        out.update({str(k): str(v) for k, v in sorted(modules.items())})
    return out


def wcs_errors(steps: Sequence[PiStepResult]) -> dict[str, float]:
    """View id -> worst WCS difference (arcsec) the session's checks recorded."""
    out: dict[str, float] = {}
    for s in steps:
        if s.id.startswith(WCS_STEP_PREFIX) and "worst_arcsec" in s.captured:
            try:
                out[s.id.removeprefix(WCS_STEP_PREFIX)] = float(s.captured["worst_arcsec"])
            except ValueError:
                continue
    return out


def solve_vs_engine(session: PiSession, steps: Sequence[PiStepResult]) -> dict[str, float]:
    """View id -> worst grid difference (arcsec) between PixInsight's solve and the engine's
    solution, from the solve steps that measured it (passed or failed)."""
    targets = {s.id: s.target for s in session.steps}
    out: dict[str, float] = {}
    for s in steps:
        value, view = s.captured.get("solve_vs_engine_arcsec"), targets.get(s.id)
        if value is None or view is None:
            continue
        try:
            out[view] = max(out.get(view, 0.0), float(value))
        except ValueError:
            continue
    return out


def _medians_agree(data: np.ndarray, recorded: float) -> bool:
    """The recorded median equals, within MEDIAN_RTOL, the lower or upper middle sample
    or their mean (conventions for an even count differ)."""
    flat = np.sort(data[np.isfinite(data)].astype(np.float64), kind="stable")
    if flat.size == 0:
        return False
    lo, hi = flat[(flat.size - 1) // 2], flat[flat.size // 2]
    return any(
        abs(recorded - m) <= MEDIAN_RTOL * max(abs(m), 1e-30) for m in (lo, hi, (lo + hi) / 2)
    )


def verify_saved(path: Path, rec: Mapping[str, object]) -> str | None:
    """None when the file matches what the script measured, else why not."""
    if not path.is_file():
        return f"{path.name} missing"
    try:
        with fits.open(path, memmap=False) as hdul:
            data = np.asarray(hdul[0].data)
    except (OSError, ValueError) as exc:
        return f"{path.name} unreadable ({exc.__class__.__name__})"
    try:
        channels, height, width = int(rec["channels"]), int(rec["height"]), int(rec["width"])
        finite_recorded = int(rec["finite"])
        medians = [float(m) for m in rec["medians"]]
    except (KeyError, TypeError, ValueError):
        return f"{path.name}: the script's record of it is incomplete"
    if len(medians) != channels:
        return f"{path.name}: script recorded {len(medians)} medians for {channels} channels"
    want = (height, width) if channels == 1 else (channels, height, width)
    if data.shape != want:
        return f"{path.name} shape {data.shape}, script recorded {want}"
    if data.dtype.kind != "f" or data.dtype.itemsize != 4:
        return f"{path.name} is {data.dtype}, expected 32-bit float"
    finite = int(np.isfinite(data).sum())
    if finite != finite_recorded:
        return f"{path.name} has {finite} finite samples, script recorded {finite_recorded}"
    planes = data.reshape(channels, height, width)
    for c, m in enumerate(medians):
        if not _medians_agree(planes[c], m):
            return (
                f"{path.name} channel {c} median {float(np.median(planes[c])):.9g}, "
                f"script recorded {m:.9g}"
            )
    return None


def check_saves(session: PiSession, record: dict) -> tuple[dict[str, Path], list[str]]:
    """Every save of ``session`` read back against what ``record`` holds of it: (view id ->
    verified file, why each other save does not count)."""
    saved: dict[str, Path] = {}
    problems = []
    recorded = record.get("saves")
    recorded = recorded if isinstance(recorded, dict) else {}
    for vid, p in session.saves.items():
        rec = recorded.get(vid)
        if not isinstance(rec, dict):
            problems.append(f"{vid} not saved by the script")
            continue
        if Path(str(rec.get("path", ""))) != Path(p):
            problems.append(
                f"{vid}: the script recorded a save to another path than {Path(p).name}"
            )
            continue
        why = verify_saved(Path(p), rec)
        if why:
            problems.append(why)
        else:
            saved[vid] = Path(p)
    return saved, problems
