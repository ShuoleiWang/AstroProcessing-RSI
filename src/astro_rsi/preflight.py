"""A Markdown report of what a set of masters can and cannot show, with warnings.

`preflight` takes the handoff and its measured conditions and writes one section after another:
the target and how the masters were verified, the observation dates, a table of the channels,
the sampling, the WCS PixInsight will read, the coverage, the depth of a mosaic, the grid, and
missing metadata and noise outliers, followed by the limits the measurement found.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from statistics import median

import numpy as np
from astropy.io import fits

from .contracts import Conditions, Handoff
from .handoff import LOOSE_PROVENANCE, frame_dates, mean_mjd, mosaic_depth
from .pixels import read_fits, tan_header_for_pixinsight

NOISE_OUTLIER_FACTOR = 3.0  # a channel's sky noise above this many times the median is flagged
EMPTY_WARN_FRACTION = 0.05  # more empty (NaN or zero) pixels than this is flagged
TAN_FIT_WARN_ARCSEC = 2.0  # the TAN-only fit PixInsight reads, farther than this from the full WCS
_BROADBAND = ("red", "green", "blue", "luminance")


@dataclass(frozen=True)
class PreflightReport:
    """The report's lines, its warnings, and the main facts as values."""

    lines: tuple[str, ...]
    warnings: tuple[str, ...]
    facts: Mapping[str, object] = field(default_factory=dict)

    def to_markdown(self) -> str:
        """The report as Markdown: findings, then warnings."""
        out = ["# Preflight", "", *self.lines, "", "## Warnings", ""]
        out += [f"- {w}" for w in self.warnings] if self.warnings else ["- none"]
        return "\n".join(out) + "\n"


@dataclass
class _Draft:
    """The report as the sections write it."""

    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    facts: dict[str, object] = field(default_factory=dict)


def _fmt(value: float | None, spec: str) -> str:
    return "n/a" if value is None else format(value, spec)


def _target_and_verification(draft: _Draft, handoff: Handoff, channel_set: str) -> None:
    kind = "mosaic" if handoff.is_mosaic else "single field"
    draft.lines.append(
        f"Target: {handoff.target or 'not recorded'}; channel set {channel_set}; {kind}."
    )
    if handoff.target is None:
        draft.warnings.append(
            "No OBJECT recorded in the masters or the QC manifests: the target name is unknown."
        )
    if handoff.target is not None and "?" in handoff.target:
        draft.lines.append(
            f"The recorded OBJECT {handoff.target!r} lost characters before the engine read it "
            "(non-ASCII replaced by '?'); it is kept as a recorded fact, not shown as the target."
        )
    if handoff.receipt_id is None:
        draft.warnings.append(f"Input is {LOOSE_PROVENANCE}.")
        draft.lines.append(
            "Masters: loose masters, no engine receipt; nothing could be verified against one."
        )
    elif handoff.masters_verified:
        draft.lines.append(
            "Masters: every master's SHA-256 equals the one the engine's receipt records."
        )
    else:
        draft.lines.append(
            "Masters: not verified (the engine's receipt records no hashes for them)."
        )


def _observation_dates(draft: _Draft, handoff: Handoff) -> None:
    dates = frame_dates(handoff.root) if handoff.receipt_id is not None else {}
    broadband = [c.name for c in handoff.channels if c.role in _BROADBAND]
    dated = [n for n in broadband if n in dates]
    if dated:
        draft.lines.append(
            "Observation dates (exposure-weighted mean of the integrated frames, from the QC "
            "manifests' headers): "
            + "; ".join(f"{n} MJD {mean_mjd(dates[n]):.2f} ({len(dates[n])} frames)" for n in dated)
        )
    undated = [n for n in broadband if n not in dates]
    if undated:
        draft.warnings.append(
            f"No observation date is recorded for the integrated frames of {', '.join(undated)}: "
            "PixInsight's plate solve gets none, so Gaia proper motions are not moved to the "
            "observation (about 0.1 px RMS at ten years); no date is guessed."
        )


def _channel_table(draft: _Draft, handoff: Handoff, conditions: Conditions) -> None:
    by_name = {c.name: c for c in conditions.channels}
    draft.lines += [
        "",
        "| channel | role | hours | frames | sky ADU | noise ADU | stars | FWHM px | FWHM arcsec "
        "| ellipticity | saturation ADU | saturated % |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in handoff.channels:
        cc = by_name.get(c.name)
        hours = _fmt(
            None if c.integration_seconds is None else c.integration_seconds / 3600.0, ".2f"
        )
        if cc is None:
            draft.lines.append(
                f"| {c.name} | {c.role} | {hours} | {c.frame_count or 'n/a'} | not measured |"
                " | | | | | | |"
            )
            continue
        frames = c.frame_count if c.frame_count is not None else "n/a"
        draft.lines.append(
            f"| {c.name} | {c.role} | {hours} | {frames} "
            f"| {cc.sky_level_adu:.2f} | {cc.sky_noise_adu:.3f} | {cc.star_count} "
            f"| {_fmt(cc.fwhm_px, '.2f')} | {_fmt(cc.fwhm_arcsec, '.2f')} "
            f"| {_fmt(cc.ellipticity, '.3f')} | {_fmt(cc.saturation_adu, '.0f')} "
            f"| {100 * cc.saturated_fraction:.4f} |"
        )
    draft.lines.append("")


def _sampling(draft: _Draft, handoff: Handoff, conditions: Conditions) -> None:
    width, height = conditions.field_deg
    draft.lines.append(
        f"Pixel scale {conditions.pixel_scale_arcsec:.4f} arcsec/px; "
        f"field {width:.3f} x {height:.3f} deg ({60 * width:.1f} x {60 * height:.1f} arcmin)."
    )
    by_name = {c.name: c for c in conditions.channels}
    fwhms = [cc.fwhm_px for cc in conditions.channels if cc.fwhm_px is not None]
    if conditions.sampling is not None and fwhms:
        # The luminance (or super luminance) FWHM, else the median over the channels.
        ref = next(
            (
                by_name[c.name].fwhm_px
                for c in handoff.channels
                if c.role in ("luminance", "super_luminance")
                and by_name.get(c.name)
                and by_name[c.name].fwhm_px is not None
            ),
            median(fwhms),
        )
        draft.facts["fwhm_px"] = ref
        draft.lines.append(
            f"Sampling: {conditions.sampling} (FWHM {ref:.2f} px). Finest scale the data can show "
            f"is about {ref * conditions.pixel_scale_arcsec:.2f} arcsec; structure below that is "
            "noise or artefact."
        )
    else:
        draft.lines.append("Sampling: unknown, no channel has a measured FWHM.")
    for cc in conditions.channels:
        if cc.fwhm_px is None:
            draft.warnings.append(
                f"{cc.name}: no FWHM ({cc.star_count} usable stars); the star size is unknown, "
                "so a deconvolution PSF has nothing to rest on."
            )


def _pixinsight_wcs(draft: _Draft, handoff: Handoff, pixel_scale_arcsec: float) -> None:
    """The TAN-only WCS each channel is written with for PixInsight 1.9.5, grouped by CD signs."""
    flips: dict[str, bool] = {}
    residuals: dict[str, float] = {}
    for c in handoff.channels:
        if not c.wcs_signs:
            draft.warnings.append(
                f"{c.name}: no WCS; colour calibration and other coordinate steps cannot run."
            )
            continue
        try:
            tan = tan_header_for_pixinsight(fits.getheader(c.path, memmap=False), c.shape)
        except ValueError as exc:
            draft.warnings.append(f"{c.name}: WCS cannot be written for PixInsight: {exc}")
            continue
        flips[c.name], residuals[c.name] = tan.flip_rows, tan.max_residual_arcsec
        scale = c.pixel_scale_arcsec or pixel_scale_arcsec
        if tan.max_residual_arcsec > TAN_FIT_WARN_ARCSEC:
            draft.warnings.append(
                f"{c.name}: the TAN-only WCS PixInsight reads is off by up to "
                f"{tan.max_residual_arcsec:.2f} arcsec ({tan.max_residual_arcsec / scale:.2f} px) "
                f"from the TAN+SIP solution (above {TAN_FIT_WARN_ARCSEC:g} arcsec): "
                "coordinate steps (Gaia matching in SPCC) work on the TAN fit."
            )
    draft.facts["flip_rows"], draft.facts["tan_residual_arcsec"] = flips, residuals

    def signature(name: str) -> tuple[str, bool, bool]:
        channel = handoff.channel(name)
        return channel.wcs_signs, channel.has_sip, flips[name]

    for group in sorted({signature(n) for n in flips}):
        signs, sip, flip = group
        names = [n for n in flips if signature(n) == group]
        worst = max(residuals[n] for n in names)
        rows = (
            "rows reversed for PixInsight and back afterwards (CD1_2 <= 0 is read mirrored); "
            if flip
            else "no row reversal needed; "
        )
        draft.lines.append(
            f"WCS for PixInsight ({', '.join(names)}; CD signs {signs}{', SIP' if sip else ''}): "
            + rows
            + f"TAN-only fit, largest difference from the full solution {worst:.3f} arcsec "
            "on a 9x9 grid."
        )


def _coverage(draft: _Draft, handoff: Handoff) -> None:
    empty: dict[str, float] = {}
    for c in handoff.channels:
        data, _ = read_fits(c.path)
        empty[c.name] = float(np.count_nonzero(~np.isfinite(data) | (data == 0))) / max(
            1, data.size
        )
    draft.facts["empty_fraction"] = empty
    draft.lines.append(
        "Empty pixels (NaN or zero): "
        + ", ".join(f"{n} {100 * v:.2f} %" for n, v in empty.items())
        + f"; coverage maps for: {', '.join(handoff.coverage) or 'none'}."
    )
    for name, value in empty.items():
        if value > EMPTY_WARN_FRACTION:
            draft.warnings.append(
                f"{name}: {100 * value:.1f} % of pixels hold no data; they are masked (NaN -> 0) "
                "for PixInsight and must stay out of background models and gates."
            )


def _mosaic_depth(draft: _Draft, handoff: Handoff) -> None:
    """A mosaic's depth is per pixel, so it is given as a median over covered pixels."""
    if not handoff.is_mosaic:
        return
    parts = []
    for c in handoff.channels:
        if c.role == "super_luminance":
            continue
        depth = mosaic_depth(handoff.root, c.path, c.name)
        if depth is not None:
            parts.append(
                f"{c.name} {depth.frames_median:g} frames / {depth.seconds_median / 3600:.2f} h "
                f"(p5-p95 {depth.frames_p5:g}-{depth.frames_p95:g} frames)"
            )
    if parts:
        draft.lines.append(
            "Mosaic depth varies across the canvas; per pixel it is the sum over panels of each "
            "panel's accepted frames (its accepted-sample map, placed through its WCS), and the "
            "hours and frames above are the median over covered pixels on a 16-px grid: "
            + "; ".join(parts)
            + "."
        )


def _grid(draft: _Draft, handoff: Handoff) -> None:
    if handoff.same_grid:
        draft.lines.append("Grid: every channel has the same shape and WCS.")
        return
    shapes = ", ".join(f"{c.name} {c.shape[0]}x{c.shape[1]}" for c in handoff.channels)
    draft.lines.append(f"Grid: channels differ ({shapes}).")
    draft.warnings.append(
        "Channels are not on one grid (shape or WCS differ): combining them needs registration "
        "first."
    )


def _metadata_and_noise(draft: _Draft, handoff: Handoff, conditions: Conditions) -> None:
    """Missing integration time, sky-noise outliers and a channel set without a standard name."""
    missing = [
        c.name
        for c in handoff.channels
        if c.role != "super_luminance" and c.integration_seconds is None
    ]
    if missing:
        draft.warnings.append(
            f"No integration-time metadata for {', '.join(missing)}: depth per channel is unknown."
        )
    noises = {
        cc.name: cc.sky_noise_adu
        for cc in conditions.channels
        if handoff.channel(cc.name).role != "super_luminance"
    }
    if len(noises) >= 2:
        mid = median(noises.values())
        for name, value in noises.items():
            if mid > 0 and value > NOISE_OUTLIER_FACTOR * mid:
                draft.warnings.append(
                    f"{name}: sky noise {value:.3g} ADU is {value / mid:.1f}x the median of the "
                    "channels."
                )
    if "+" in conditions.channel_set:
        draft.warnings.append(f"Channel set {conditions.channel_set} has no standard name.")


def preflight(handoff: Handoff, conditions: Conditions) -> PreflightReport:
    """Summarise the handoff and its measured conditions, and warn about what is missing or
    unusual in them."""
    draft = _Draft(
        facts={
            "target": handoff.target,
            "receipt_id": handoff.receipt_id,
            "is_mosaic": handoff.is_mosaic,
            "same_grid": handoff.same_grid,
            "channel_set": conditions.channel_set,
            "pixel_scale_arcsec": conditions.pixel_scale_arcsec,
            "field_deg": conditions.field_deg,
            "sampling": conditions.sampling,
            "integration_hours": dict(conditions.integration_hours),
            "masters_verified": handoff.masters_verified,
        }
    )
    _target_and_verification(draft, handoff, conditions.channel_set)
    _observation_dates(draft, handoff)
    _channel_table(draft, handoff, conditions)
    _sampling(draft, handoff, conditions)
    _pixinsight_wcs(draft, handoff, conditions.pixel_scale_arcsec)
    _coverage(draft, handoff)
    _mosaic_depth(draft, handoff)
    _grid(draft, handoff)
    _metadata_and_noise(draft, handoff, conditions)
    draft.lines += ["", "Limits of the data:"] + [f"- {n}" for n in conditions.notes]
    return PreflightReport(
        lines=tuple(draft.lines), warnings=tuple(draft.warnings), facts=draft.facts
    )
