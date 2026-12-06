"""Render a ``PiSession`` into one self-contained PixInsight JavaScript file.

The file holds the session as JSON (``ASTRO_RSI_SESSION``), then the runtime (``runtime.js``,
package data) that opens the inputs, checks their WCS, runs the steps, saves the outputs and
writes the result file the runner reads.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from importlib import resources
from pathlib import Path

from ..contracts import PiSession, PiStep

RESULT_FORMAT = 1  # written into the session; the runtime copies it into the result file
WCS_STEP_PREFIX = "wcs:"  # the runtime records the WCS check of view v as step "wcs:v"


def runtime_source() -> str:
    """The text of ``runtime.js``."""
    return resources.files(__package__).joinpath("runtime.js").read_text(encoding="utf-8")


def _absolute(path: Path | str, what: str) -> str:
    """``path`` as a string, refused when it is relative."""
    p = Path(path)
    if not p.is_absolute():
        raise ValueError(f"{what}: path must be absolute, got {str(path)!r}")
    return str(p)


def _value(value: object, where: str) -> object:
    """Plain JSON for a parameter value; markers ({"$enum": ...}) pass through."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{where}: non-finite number {value!r}")
        return value
    if isinstance(value, Path):
        return _absolute(value, where)
    if isinstance(value, (list, tuple)):
        return [_value(v, f"{where}[{i}]") for i, v in enumerate(value)]
    if isinstance(value, Mapping):
        if len(value) != 1 or not str(next(iter(value))).startswith("$"):
            raise ValueError(f"{where}: objects are only allowed as single-key markers")
        key, arg = next(iter(value.items()))
        return {key: _value(arg, f"{where}.{key}")}
    raise ValueError(f"{where}: unsupported value type {type(value).__name__}")


def _step(step: PiStep) -> dict[str, object]:
    """A step as the runtime reads it, after checking its shape."""
    if step.process == "script":
        if not step.script:
            raise ValueError(f"step {step.id}: a script step needs a body")
    elif step.script is not None:
        raise ValueError(f"step {step.id}: only process 'script' takes a body")
    reserved = sorted(k for k in step.params if str(k).startswith("$"))
    if reserved:
        raise ValueError(f"step {step.id}: parameter names may not start with '$': {reserved}")
    if len(set(step.creates)) != len(step.creates) or not all(step.creates):
        raise ValueError(f"step {step.id}: creates must be distinct, non-empty view ids")
    return {
        "id": step.id,
        "process": step.process,
        "params": {str(k): _value(v, f"{step.id}.{k}") for k, v in step.params.items()},
        "target": step.target,
        "mask": step.mask,
        "capture": dict(step.capture),
        "script": step.script,
        "creates": list(step.creates),
    }


# PixInsight's imageToCelestial against the TAN header as written: far below half a pixel,
# so it catches a mirrored solution and a pixel-convention error alike.
WCS_TOLERANCE_ARCSEC = 0.1


def session_object(
    session: PiSession,
    result_path: Path,
    wcs_checks: Mapping[str, list[dict]] | None = None,
    wcs_tolerance_arcsec: float = WCS_TOLERANCE_ARCSEC,
) -> dict[str, object]:
    """The session object embedded in the script: inputs, WCS checks, steps and saves, every
    path checked to be absolute."""
    ids = [s.id for s in session.steps]
    if len(set(ids)) != len(ids):
        raise ValueError(f"step ids are not unique: {ids}")
    reserved = [i for i in ids if i.startswith(WCS_STEP_PREFIX)]
    if reserved:
        raise ValueError(
            f"step ids may not start with {WCS_STEP_PREFIX!r}, which names the runtime's WCS "
            f"checks: {reserved}"
        )
    checks = []
    for view, points in (wcs_checks or {}).items():
        if view not in session.opens:
            raise ValueError(f"WCS check for {view!r}, which the session does not open")
        if not points:
            raise ValueError(f"WCS check for {view!r} has no points")
        rows = []
        for p in points:
            if set(p) != {"x", "y", "ra_deg", "dec_deg"}:
                raise ValueError(f"WCS point needs exactly x, y, ra_deg, dec_deg: {p}")
            rows.append(
                {k: _value(float(p[k]), f"wcs.{view}.{k}") for k in ("x", "y", "ra_deg", "dec_deg")}
            )
        checks.append([view, rows])
    if not (wcs_tolerance_arcsec > 0 and math.isfinite(wcs_tolerance_arcsec)):
        raise ValueError("wcs_tolerance_arcsec must be a positive number")
    return {
        "format": RESULT_FORMAT,
        "result_path": _absolute(result_path, "result_path"),
        "opens": [[k, _absolute(v, f"opens[{k}]")] for k, v in session.opens.items()],
        "wcs_checks": checks,
        "wcs_tolerance_arcsec": float(wcs_tolerance_arcsec),
        "steps": [_step(s) for s in session.steps],
        "saves": [[k, _absolute(v, f"saves[{k}]")] for k, v in session.saves.items()],
    }


PREAMBLE_MARKER = "// astro-rsi-preamble: "


def _preamble(session: PiSession) -> str:
    """Preprocessor lines script steps ask for (``PREAMBLE_MARKER``), once each, in order with
    the ``#engine`` line first; empty when no step asks."""
    lines: list[str] = []
    for step in session.steps:
        for line in (step.script or "").splitlines():
            if line.startswith(PREAMBLE_MARKER):
                text = line[len(PREAMBLE_MARKER) :]
                if not text.startswith(("#engine ", "#define ", "#include ")):
                    raise ValueError(
                        f"step {step.id}: preamble lines must be #engine, #define or #include"
                    )
                if text not in lines:
                    lines.append(text)
    engines = {line for line in lines if line.startswith("#engine ")}
    if len(engines) > 1:
        raise ValueError(f"steps ask for different script engines: {sorted(engines)}")
    lines.sort(key=lambda line: not line.startswith("#engine "))  # stable: the engine line first
    return "".join(f"{line}\n" for line in lines) + ("\n" if lines else "")


def render_session(
    session: PiSession,
    result_path: Path,
    wcs_checks: Mapping[str, list[dict]] | None = None,
    wcs_tolerance_arcsec: float = WCS_TOLERANCE_ARCSEC,
) -> str:
    """The script text; the same session always renders to the same bytes.

    The session is embedded as ASCII-only JSON, so quotes, backslashes,
    non-ASCII paths and line separators cannot end a string early.
    """
    obj = session_object(session, result_path, wcs_checks, wcs_tolerance_arcsec)
    payload = json.dumps(obj, ensure_ascii=True, allow_nan=False, indent=1)
    payload = payload.replace("</", "<\\/")
    return (
        "// Generated by astro_rsi.pi.script; do not edit.\n"
        f"{_preamble(session)}"
        f"var ASTRO_RSI_SESSION = {payload};\n\n"
        f"{runtime_source()}\n"
        "astroRsiRun(ASTRO_RSI_SESSION);\n"
    )
