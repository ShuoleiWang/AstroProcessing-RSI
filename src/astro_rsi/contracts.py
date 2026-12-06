"""Types the modules exchange.

Plain frozen dataclasses with no behaviour beyond small accessors: a module
takes and returns these, so each one can be read and tested on its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

# --------------------------------------------------------------------------
# What the preprocessing engine handed over
# --------------------------------------------------------------------------

ChannelRole = Literal["luminance", "red", "green", "blue", "narrowband", "super_luminance", "other"]

# Filter tokens of the emission lines (lower case) -> the line. A channel with one of these
# tokens has the role "narrowband".
EMISSION_LINES: Mapping[str, str] = {
    "ha": "Ha",
    "h-alpha": "Ha",
    "halpha": "Ha",
    "h_alpha": "Ha",
    "sii": "SII",
    "s2": "SII",
    "s-ii": "SII",
    "oiii": "OIII",
    "o3": "OIII",
    "o-iii": "OIII",
    "nii": "NII",
    "n2": "NII",
    "n-ii": "NII",
}


@dataclass(frozen=True)
class Channel:
    """One linear master of the engine's published directory (read-only)."""

    name: str  # the engine's FILTER token: "L", "R", "Ha", "SuperL", ...
    role: ChannelRole
    path: Path
    shape: tuple[int, int]  # (rows, columns)
    integration_seconds: float | None
    frame_count: int | None
    pixel_scale_arcsec: float | None
    wcs_signs: str  # signs of CD1_1, CD1_2, CD2_1, CD2_2, e.g. "--+-"
    has_sip: bool


@dataclass(frozen=True)
class Handoff:
    """A set of linear masters as the engine published it, or as loose files."""

    root: Path
    receipt_id: str | None
    target: str | None  # OBJECT, when the engine recorded one
    channels: tuple[Channel, ...]
    color_cube: Path | None  # the engine's linear LRGB.fits / RGB.fits
    is_mosaic: bool
    same_grid: bool  # every channel has the same shape and WCS
    coverage: Mapping[str, Path] = field(default_factory=dict)  # channel -> map
    # True: every master's SHA-256 equals the one the engine's receipt records.
    # None: the receipt records no hashes, or there is no receipt. A mismatch is
    # never represented here: reading the handoff fails.
    masters_verified: bool | None = None

    def channel(self, name: str) -> Channel:
        for c in self.channels:
            if c.name == name:
                return c
        raise KeyError(name)


# --------------------------------------------------------------------------
# What the data are, measured (never assumed)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ChannelConditions:
    """What was measured on one master."""

    name: str
    sky_level_adu: float
    sky_noise_adu: float  # per pixel, robust
    star_count: int
    fwhm_px: float | None  # None when too few stars were measured
    fwhm_arcsec: float | None
    ellipticity: float | None
    saturation_adu: float | None  # level at which star cores flatten
    saturated_fraction: float
    # Per-pixel noise over neighbour-difference noise; above 1 when resampling
    # correlated neighbouring pixels. None when it was not measured.
    noise_correlation: float | None = None


Sampling = Literal["undersampled", "critical", "oversampled"]  # FWHM/px <2, 2-3.5, >3.5


@dataclass(frozen=True)
class Conditions:
    """What was measured on a handoff: the set as a whole and each channel."""

    pixel_scale_arcsec: float
    field_deg: tuple[float, float]  # (width, height)
    channel_set: str  # canonical: "L", "RGB", "LRGB", "HaLRGB", "SHO", "HOO", ...
    integration_hours: Mapping[str, float]
    channels: tuple[ChannelConditions, ...]
    sampling: Sampling | None
    notes: tuple[str, ...] = ()  # limits the data set, in plain words


# --------------------------------------------------------------------------
# A bound on a measured value
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Range:
    """Inclusive bounds on a value; None leaves a side open."""

    low: float | None
    high: float | None
    unit: str = ""

    def contains(self, value: float) -> bool:
        if value != value:  # NaN is never inside a range
            return False
        if self.low is not None and value < self.low:
            return False
        if self.high is not None and value > self.high:
            return False
        return True


# --------------------------------------------------------------------------
# Defect gates: they can veto, they cannot approve
# --------------------------------------------------------------------------

# VETO: the value lies outside its range. NO_VETO: inside it, which is not approval.
# NO_RANGE: measured, but no range was given for it. NOT_MEASURED: the gate could
# not measure, with the reason in ``detail``; never a pass.
GateVerdict = Literal["VETO", "NO_VETO", "NO_RANGE", "NOT_MEASURED"]


@dataclass(frozen=True)
class GateResult:
    """One measured value of a gate and the verdict on it."""

    gate: str  # the result id: the gate's id, or "gate:sub"
    verdict: GateVerdict
    value: float | None
    allowed: Range | None
    samples: int  # how many stars/tiles/pixels the value rests on
    detail: str
    worst: tuple[tuple[int, int], ...] = ()  # (row, column) of the worst places


# --------------------------------------------------------------------------
# PixInsight steps
# --------------------------------------------------------------------------

StepStatus = Literal["OK", "FAILED", "TIMEOUT", "NOT_STARTED"]


@dataclass(frozen=True)
class PiStep:
    """One process execution. ``params`` holds every parameter the result
    depends on; nothing is left to the process's remembered state."""

    id: str  # unique within a session: "spcc", "bxt_l", ...
    process: str  # PixInsight process class, or "script" for raw JavaScript
    params: Mapping[str, object]
    target: str | None  # view id the process runs on; None for global execution
    mask: str | None = None  # view id used as mask
    # name -> regex matched against the step's console text; the first match is captured,
    # every match when the name ends in "*"
    capture: Mapping[str, str] = field(default_factory=dict)
    script: str | None = None  # JavaScript body when process == "script"
    creates: tuple[str, ...] = ()  # ids for the new views the step opens, in order


@dataclass(frozen=True)
class PiSession:
    """Steps that run in one PixInsight instance, in order."""

    opens: Mapping[str, Path]  # view id -> file to open first
    steps: tuple[PiStep, ...]
    saves: Mapping[str, Path]  # view id -> new file (create-only)
    timeout_seconds: int = 1800


@dataclass(frozen=True)
class PiStepResult:
    """What one step of a session did."""

    id: str
    status: StepStatus
    seconds: float
    captured: Mapping[str, str]
    console_tail: str


@dataclass(frozen=True)
class PiSessionResult:
    """What a session did; ``status`` is OK only when everything was verified."""

    status: StepStatus  # OK only if every step and every save was verified
    steps: tuple[PiStepResult, ...]
    saved: Mapping[str, Path]  # verified by reading the file back
    seconds: float
    conclusion: str  # one line, printed on every exit path
    startup_seconds: float | None = None  # launch until the script's first line
    # view id -> worst difference between PixInsight's coordinates and ours
    wcs_error_arcsec: Mapping[str, float] = field(default_factory=dict)
    # "PixInsight" -> version and build, each RC-Astro module that ran -> version
    versions: Mapping[str, str] = field(default_factory=dict)
    # view id -> worst difference at the check points between PixInsight's own plate
    # solution and the engine's, for every solve step that ran (passed or failed)
    solve_vs_engine_arcsec: Mapping[str, float] = field(default_factory=dict)
