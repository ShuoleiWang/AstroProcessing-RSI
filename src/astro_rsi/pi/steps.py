"""Builders of ``PiStep`` with every parameter of the process set explicitly.

Each builder sets every writable parameter that a fresh instance of the process
declares in PixInsight 1.9.5 (build 1706, with the RCAstroSuite installed for it);
the runtime refuses a step that leaves one unset or names one the instance does
not declare, so a renamed or added parameter fails the step instead of passing
with a remembered value. Arguments that change pixels have no defaults.

Value markers understood by the runtime: ``enum("Gaia.prototype.DataRelease_3")``,
``view("id")`` (checked to exist), ``curve("name")`` (data from PixInsight's
filters.xspd) and ``white_reference("name")`` (white-references.xspd).

``verified.json`` records which processes were run in PixInsight through these builders and
what was measured; ``PROCESSES`` lists every process a builder here runs.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from ..contracts import PiStep
from .script import PREAMBLE_MARKER

# ---------------------------------------------------------------- markers


def enum(name: str) -> dict[str, str]:
    """A parameter value naming a process constant, resolved to its number in PixInsight."""
    return {"$enum": name}


def view(view_id: str) -> dict[str, str]:
    """A parameter value naming a view; the runtime checks that the view exists."""
    return {"$view": view_id}


def curve(name: str) -> dict[str, str]:
    """A parameter value replaced by the data of the curve ``name`` in filters.xspd."""
    return {"$curve": name}


def white_reference(name: str) -> dict[str, str]:
    """A parameter value replaced by the data of ``name`` in white-references.xspd."""
    return {"$white": name}


# Settings of the non-RC-Astro processes as a fresh 1.9.5 instance has them. They are
# public PixInsight defaults, offered so a caller can pass them explicitly
# (``settings=GRADIENT_CORRECTION_1_9_5``) or override single values.
GRADIENT_CORRECTION_1_9_5: Mapping[str, object] = {
    "reference": 0.50,
    "lowThreshold": 0.20,
    "lowTolerance": 0.50,
    "highThreshold": 0.05,
    "highTolerance": 0.00,
    "iterations": 15,
    "scale": 5.00,
    "smoothness": 0.40,
    "downsamplingFactor": 16,
    "protection": True,
    "protectionThreshold": 0.10,
    "protectionAmount": 0.50,
    "protectionSmoothingFactor": 16,
    "lowClippingLevel": 0.000076,
    "automaticConvergence": False,
    "convergenceLimit": 0.00001,
    "maxIterations": 10,
    "useSimplification": False,
    "simplificationDegree": 1,
    "simplificationScale": 1024,
    "generateSimpleModel": False,
    "generateGradientModel": False,
    "generateProtectionMasks": False,
    "gridSamplingDelta": 16,
}

_PSF_1_9_5: Mapping[str, object] = {
    "broadbandIntegrationStepSize": 0.50,
    "narrowbandIntegrationSteps": 10,
    "catalogId": "GaiaDR3SP",
    "limitMagnitude": 12.00,
    "autoLimitMagnitude": True,
    "psfStructureLayers": 5,
    "saturationThreshold": 0.75,
    "saturationRelative": True,
    "saturationShrinkFactor": 0.10,
    "psfNoiseLayers": 1,
    "psfHotPixelFilterRadius": 1,
    "psfNoiseReductionFilterRadius": 0,
    "psfMinStructureSize": 0,
    "psfMinSNR": 40.00,
    "psfMaxStars": 24576,
    "psfSearchTolerance": 4.00,
    "psfChannelSearchTolerance": 2.00,
}
SPCC_SETTINGS_1_9_5: Mapping[str, object] = {
    **_PSF_1_9_5,
    "targetSourceCount": 8000,
    "psfAllowClusteredSources": True,
    "psfType": enum("SpectrophotometricColorCalibration.prototype.PSFType_Auto"),
    "psfGrowth": 1.25,
}
SPFC_SETTINGS_1_9_5: Mapping[str, object] = {
    **_PSF_1_9_5,
    "rejectionLimit": 0.30,
    "minMagnitude": 0.00,
    "psfAllowClusteredSources": False,
    "psfType": enum("SpectrophotometricFluxCalibration.prototype.PSFType_Auto"),
    "psfGrowth": 1.75,
}
# Narrowband fields; unused in broadband mode but still set.
_NARROWBAND_1_9_5 = {
    "redFilterWavelength": 656.3,
    "redFilterBandwidth": 3.0,
    "greenFilterWavelength": 500.7,
    "greenFilterBandwidth": 3.0,
    "blueFilterWavelength": 500.7,
    "blueFilterBandwidth": 3.0,
}
# Gaia search fields; a "configure" command does not use them but they are set.
_GAIA_SEARCH_1_9_5: Mapping[str, object] = {
    "centerRA": 0.0,
    "centerDec": 0.0,
    "radius": 1.0,
    "magnitudeLow": -1.5,
    "magnitudeHigh": 26.0,
    "sourceLimit": 4294967295,
    "excessLimit": 4294967295,
    "requiredFlags": 0,
    "inclusionFlags": 0,
    "exclusionFlags": 0,
    "normalizeSpectrum": False,
    "photonFluxUnits": False,
    "verbosity": 2,
    "sortBy": enum("Gaia.prototype.SortBy_G"),
    "generateTextOutput": False,
    "generateBinaryOutput": False,
    "textFormat": enum("Gaia.prototype.TextFormat_TabularCompound"),
    "textHeaders": enum("Gaia.prototype.TextHeaders_SearchParametersAndTableColumns"),
    "outputFilePath": "",
}

_IDENTITY_CURVE = [[0.0, 0.0], [1.0, 1.0]]
CURVE_CHANNELS = ("R", "G", "B", "K", "A", "L", "a", "b", "c", "H", "S")
Interpolation = Literal["AkimaSubsplines", "CubicSpline", "Linear"]


def _settings(given: Mapping[str, object], expected: Mapping[str, object], what: str) -> dict:
    """``given`` as a dict, refused unless it names exactly the keys of ``expected``."""
    missing = sorted(set(expected) - set(given))
    extra = sorted(set(given) - set(expected))
    if missing or extra:
        raise ValueError(f"{what} settings: missing {missing}, unknown {extra}")
    return dict(given)


def _absolute(paths: Sequence[Path], what: str) -> list[str]:
    """The paths as strings, refused when one is relative or there are none."""
    out = []
    for p in paths:
        if not Path(p).is_absolute():
            raise ValueError(f"{what}: path must be absolute: {p}")
        out.append(str(p))
    if not out:
        raise ValueError(f"{what}: no files")
    return out


# ---------------------------------------------------------------- RC-Astro


def blur_xterminator(
    step_id: str,
    target: str,
    *,
    ml_version: int,
    correct_only: bool,
    sharpen_stars: float,
    adjust_star_halos: float,
    sharpen_nonstellar: float,
    auto_nonstellar_psf: bool,
    nonstellar_diameter: float,
    lunar_planetary: bool,
    overlap: float,
) -> PiStep:
    """BlurXTerminator on ``target`` with every setting given (none read from the settings
    file)."""
    params = {
        "ml_version": ml_version,
        "correct_only": correct_only,
        "sharpen_stars": sharpen_stars,
        "adjust_star_halos": adjust_star_halos,
        "nonstellar_diameter": nonstellar_diameter,
        "auto_nonstellar_psf": auto_nonstellar_psf,
        "sharpen_nonstellar": sharpen_nonstellar,
        "lunar_planetary": lunar_planetary,
        "overlap": overlap,
    }
    return PiStep(step_id, "BlurXTerminator", params, target)


def noise_xterminator(
    step_id: str,
    target: str,
    *,
    ml_version: int,
    denoise: float,
    detail: float,
    iterations: int,
    overlap: float,
) -> PiStep:
    """One denoise amount for all frequencies and colours (both separations off).

    The separated amounts are set to the same values so nothing comes from the
    settings file; with the separations off they are not used.
    """
    params = {
        "ml_version": ml_version,
        "denoise": denoise,
        "enable_color_separation": False,
        "enable_frequency_separation": False,
        "denoise_intensity": denoise,
        "denoise_color": denoise,
        "denoise_high_freq": denoise,
        "denoise_low_freq": denoise,
        "denoise_intensity_high_freq": denoise,
        "denoise_intensity_low_freq": denoise,
        "denoise_color_high_freq": denoise,
        "denoise_color_low_freq": denoise,
        "frequency_scale": 5.0,
        "iterations": iterations,
        "detail": detail,
        "overlap": overlap,
    }
    return PiStep(step_id, "NoiseXTerminator", params, target)


def star_xterminator(
    step_id: str,
    target: str,
    *,
    stars_view: str | None,
    ml_version: int,
    unscreen: bool,
    remove_spikes: bool,
    remove_aureoles: bool,
    remove_reflections: bool,
    overlap: float,
) -> PiStep:
    """Replace ``target`` by its starless image; with ``stars_view`` also create the stars."""
    params: dict[str, object] = {
        "ml_version": ml_version,
        "output_stars": stars_view is not None,
        "unscreen": unscreen,
        "remove_stars": True,
        "remove_spikes": remove_spikes,
        "remove_aureoles": remove_aureoles,
        "remove_reflections": remove_reflections,
        "overlap": overlap,
    }
    creates = (stars_view,) if stars_view is not None else ()
    return PiStep(step_id, "StarXTerminator", params, target, creates=creates)


# ---------------------------------------------------------------- background and colour


def gradient_correction(step_id: str, target: str, *, settings: Mapping[str, object]) -> PiStep:
    """GradientCorrection with ``settings`` naming every parameter (start from
    ``GRADIENT_CORRECTION_1_9_5``)."""
    return PiStep(
        step_id,
        "GradientCorrection",
        _settings(settings, GRADIENT_CORRECTION_1_9_5, "GradientCorrection"),
        target,
    )


def gaia_configure(
    step_id: str, *, release: Literal["DR3", "DR3_SP"], files: Sequence[Path]
) -> PiStep:
    """Point PixInsight's Gaia process at the local database ``files`` of ``release``, for the
    steps after it (SPCC and SPFC use DR3_SP, the plate solve DR3)."""
    params = {
        "command": "configure",
        **_GAIA_SEARCH_1_9_5,
        "dataRelease": enum(
            {"DR3": "Gaia.prototype.DataRelease_3", "DR3_SP": "Gaia.prototype.DataRelease_3_SP"}[
                release
            ]
        ),
        "databaseFilePaths": [[p] for p in _absolute(files, "Gaia database")],
    }
    return PiStep(step_id, "Gaia", params, None)


def spcc(
    step_id: str,
    target: str,
    *,
    red_curve: str,
    green_curve: str,
    blue_curve: str,
    qe_curve: str,
    white_reference_name: str,
    neutralize_background: bool,
    background_low: float,
    background_high: float,
    background_roi: tuple[int, int, int, int] | None,
    background_view: str | None,
    settings: Mapping[str, object],
) -> PiStep:
    """SpectrophotometricColorCalibration in broadband mode with the named filter, sensor and
    white-reference curves; ``background_roi`` (x0, y0, x1, y1) or None for the whole image."""
    roi = _roi(background_roi)
    params = {
        "applyCalibration": True,
        "narrowbandMode": False,
        "narrowbandOptimizeStars": False,
        "whiteReferenceSpectrum": white_reference(white_reference_name),
        "whiteReferenceName": white_reference_name,
        "redFilterTrCurve": curve(red_curve),
        "redFilterName": red_curve,
        "greenFilterTrCurve": curve(green_curve),
        "greenFilterName": green_curve,
        "blueFilterTrCurve": curve(blue_curve),
        "blueFilterName": blue_curve,
        **_NARROWBAND_1_9_5,
        "deviceQECurve": curve(qe_curve),
        "deviceQECurveName": qe_curve,
        **_settings(settings, SPCC_SETTINGS_1_9_5, "SPCC"),
        "neutralizeBackground": neutralize_background,
        "backgroundReferenceViewId": view(background_view) if background_view else "",
        "backgroundLow": background_low,
        "backgroundHigh": background_high,
        "backgroundUseROI": background_roi is not None,
        "backgroundROIX0": roi[0],
        "backgroundROIY0": roi[1],
        "backgroundROIX1": roi[2],
        "backgroundROIY1": roi[3],
        "generateGraphs": False,
        "generateStarMaps": False,
        "generateTextFiles": False,
        "outputDirectory": "",
    }
    return PiStep(step_id, "SpectrophotometricColorCalibration", params, target)


def spfc(
    step_id: str,
    target: str,
    *,
    gray_curve: str | None,
    rgb_curves: tuple[str, str, str] | None,
    qe_curve: str,
    settings: Mapping[str, object],
) -> PiStep:
    """Flux calibration of a gray image (``gray_curve``) or a colour image (``rgb_curves``)."""
    if (gray_curve is None) == (rgb_curves is None):
        raise ValueError("spfc: give exactly one of gray_curve and rgb_curves")
    chosen = (gray_curve, None, None, None) if gray_curve is not None else (None, *rgb_curves)
    if any(c is not None and not c for c in chosen):
        raise ValueError("spfc: a curve name may not be empty")
    names = ("gray", "red", "green", "blue")
    params: dict[str, object] = {"narrowbandMode": False}
    for n, c in zip(names, chosen, strict=True):
        params[f"{n}FilterTrCurve"] = curve(c) if c is not None else ""
        params[f"{n}FilterName"] = c if c is not None else ""
    params.update({"grayFilterWavelength": 656.3, "grayFilterBandwidth": 3.0, **_NARROWBAND_1_9_5})
    params.update({"deviceQECurve": curve(qe_curve), "deviceQECurveName": qe_curve})
    params.update(_settings(settings, SPFC_SETTINGS_1_9_5, "SPFC"))
    params.update(
        {
            "generateGraphs": False,
            "generateStarMaps": False,
            "generateTextFiles": False,
            "outputDirectory": "",
        }
    )
    return PiStep(step_id, "SpectrophotometricFluxCalibration", params, target)


def mgc(
    step_id: str,
    target: str,
    *,
    mars_files: Sequence[Path] | None,
    reference_view: str | None,
    mars_filters: tuple[str, str, str, str],
    gradient_scale: int,
    structure_separation: int,
    model_smoothness: float,
    min_field_ratio: float,
    max_field_ratio: float,
    enforce_field_limits: bool,
    scale_factors: tuple[float, float, float],
    model_view: str | None,
) -> PiStep:
    """MultiscaleGradientCorrection against MARS (``mars_files``) or a reference image.

    SPFC must have run on ``target`` earlier in the same session. ``mars_filters``
    are the MARS groups for gray, red, green, blue. With ``model_view`` the
    gradient model is kept as a new image of that id.
    """
    if (mars_files is None) == (reference_view is None):
        raise ValueError("mgc: give exactly one of mars_files and reference_view")
    params: dict[str, object] = {
        "useMARSDatabase": mars_files is not None,
        "marsDatabaseFiles": [[True, p] for p in _absolute(mars_files, "MARS")]
        if mars_files
        else [],
        "grayMARSFilter": mars_filters[0],
        "redMARSFilter": mars_filters[1],
        "greenMARSFilter": mars_filters[2],
        "blueMARSFilter": mars_filters[3],
        "referenceImageId": view(reference_view) if reference_view else "",
        "gradientScale": gradient_scale,
        "structureSeparation": structure_separation,
        "modelSmoothness": model_smoothness,
        "minFieldRatio": min_field_ratio,
        "maxFieldRatio": max_field_ratio,
        "enforceFieldLimits": enforce_field_limits,
        "scaleFactorRK": scale_factors[0],
        "scaleFactorG": scale_factors[1],
        "scaleFactorB": scale_factors[2],
        "showGradientModel": model_view is not None,
        "command": "",
    }
    creates = (model_view,) if model_view is not None else ()
    return PiStep(step_id, "MultiscaleGradientCorrection", params, target, creates=creates)


# ---------------------------------------------------------------- combination and stretch


def channel_combination(
    step_id: str,
    *,
    red: str,
    green: str,
    blue: str,
    output: str,
    inherit_astrometric_solution: bool,
) -> PiStep:
    """Combine three gray views into a new RGB image named ``output``."""
    params = {
        "colorSpace": enum("ChannelCombination.prototype.RGB"),
        "channels": [[True, view(red)], [True, view(green)], [True, view(blue)]],
        "inheritAstrometricSolution": inherit_astrometric_solution,
    }
    return PiStep(step_id, "ChannelCombination", params, None, creates=(output,))


def lrgb_combination(
    step_id: str,
    target: str,
    *,
    luminance: str,
    lightness: float,
    saturation: float,
    clip_highlights: bool,
    noise_reduction: tuple[int, int] | None,
    inherit_astrometric_solution: bool,
) -> PiStep:
    """Replace the lightness of the RGB ``target`` by ``luminance``.

    ``noise_reduction`` is (layers removed, layers protected) or None for off.
    """
    layers = noise_reduction or (4, 2)
    params = {
        "channels": [
            [False, "", 1.0],
            [False, "", 1.0],
            [False, "", 1.0],
            [True, view(luminance), 1.0],
        ],
        "mL": lightness,
        "mc": saturation,
        "clipHighlights": clip_highlights,
        "noiseReduction": noise_reduction is not None,
        "layersRemoved": layers[0],
        "layersProtected": layers[1],
        "inheritAstrometricSolution": inherit_astrometric_solution,
    }
    return PiStep(step_id, "LRGBCombination", params, target)


def stretch_rows(shadows: float, midtones: float, highlights: float) -> list[list[float]]:
    """Histogram rows (R, G, B, RGB/K, alpha) applying one stretch to the combined channel."""
    identity = [0.0, 0.5, 1.0, 0.0, 1.0]
    return [identity, identity, identity, [shadows, midtones, highlights, 0.0, 1.0], identity]


def histogram_transformation(
    step_id: str, target: str, *, rows: Sequence[Sequence[float]]
) -> PiStep:
    """``rows``: five rows [c0, m, c1, r0, r1] for R, G, B, RGB/K and alpha."""
    table = [[float(v) for v in r] for r in rows]
    if len(table) != 5 or any(len(r) != 5 for r in table):
        raise ValueError("histogram_transformation: need 5 rows of 5 numbers")
    return PiStep(step_id, "HistogramTransformation", {"H": table}, target)


def curves_transformation(
    step_id: str,
    target: str,
    *,
    curves: Mapping[str, tuple[Sequence[Sequence[float]], Interpolation]],
    mask: str | None,
) -> PiStep:
    """Curves for the named channels; every other channel gets the identity curve. Each
    curve needs two or more points with increasing x, all within [0, 1]."""
    unknown = sorted(set(curves) - set(CURVE_CHANNELS))
    if unknown:
        raise ValueError(f"curves_transformation: unknown channels {unknown}")
    params: dict[str, object] = {}
    for ch in CURVE_CHANNELS:
        points, kind = curves.get(ch, (_IDENTITY_CURVE, "AkimaSubsplines"))
        params[ch] = _points(points, f"curves_transformation {ch}")
        params[f"{ch}t"] = enum(f"CurvesTransformation.prototype.{kind}")
    return PiStep(step_id, "CurvesTransformation", params, target, mask=mask)


def pixel_math(
    step_id: str,
    target: str,
    *,
    expression: str | Sequence[str],
    symbols: str,
    rescale: bool,
    truncate: bool,
    use_64bit: bool,
    new_image: str | None,
    mask: str | None,
) -> PiStep:
    """``expression``: one expression for all channels, or (R/K, G, B) and optionally alpha.

    With ``new_image`` the result is a new 32-bit float image of that id and the
    target is unchanged.
    """
    if isinstance(expression, str):
        exprs, single = [expression, "", "", ""], True
    else:
        exprs = list(expression)
        if len(exprs) not in (3, 4):
            raise ValueError("pixel_math: give one expression or 3-4 channel expressions")
        exprs, single = (exprs + [""])[:4], False
    params = {
        "expression": exprs[0],
        "expression1": exprs[1],
        "expression2": exprs[2],
        "expression3": exprs[3],
        "useSingleExpression": single,
        "symbols": symbols,
        "clearImageCacheAndExit": False,
        "cacheGeneratedImages": False,
        "generateOutput": True,
        "singleThreaded": False,
        "optimization": True,
        "use64BitWorkingImage": use_64bit,
        "rescale": rescale,
        "rescaleLower": 0.0,
        "rescaleUpper": 1.0,
        "truncate": truncate,
        "truncateLower": 0.0,
        "truncateUpper": 1.0,
        "createNewImage": new_image is not None,
        "showNewImage": True,
        "newImageId": new_image or "",
        "newImageWidth": 0,
        "newImageHeight": 0,
        "newImageAlpha": False,
        "newImageColorSpace": enum("PixelMath.prototype.SameAsTarget"),
        "newImageSampleFormat": enum("PixelMath.prototype.f32"),
    }
    return PiStep(step_id, "PixelMath", params, target, mask=mask)


# ---------------------------------------------------------------- shared helpers


def _enum_of(process: str, name: str) -> dict[str, str]:
    """``enum`` of the constant ``name`` of ``process``'s prototype."""
    return enum(f"{process}.prototype.{name}")


def _roi(roi: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    """A checked region (x0, y0, x1, y1); all zeros for None (no region)."""
    if roi is None:
        return (0, 0, 0, 0)
    x0, y0, x1, y1 = (int(v) for v in roi)
    if not (0 <= x0 < x1 and 0 <= y0 < y1):
        raise ValueError(f"ROI must be (x0, y0, x1, y1) with x0 < x1 and y0 < y1: {roi}")
    return (x0, y0, x1, y1)


def _points(points: Sequence[Sequence[float]], what: str) -> list[list[float]]:
    """Curve points as floats, checked: two or more, x increasing, all within [0, 1]."""
    table = [[float(x), float(y)] for x, y in points]
    xs = [p[0] for p in table]
    if len(table) < 2 or xs != sorted(xs) or len(set(xs)) != len(xs):
        raise ValueError(f"{what}: need two or more points with increasing x")
    if any(not (0.0 <= v <= 1.0) for p in table for v in p):
        raise ValueError(f"{what}: points must lie in [0, 1]")
    return table


# ---------------------------------------------------------------- masks and extraction

ColorSpace = Literal["RGB", "CIEXYZ", "CIELab", "CIELch", "HSV", "HSI"]
SampleFormat = Literal["SameAsSource", "i8", "i16", "i32", "f32", "f64"]


def range_selection(
    step_id: str,
    target: str,
    *,
    output: str,
    low: float,
    high: float,
    fuzziness: float,
    smoothness: float,
    screening: bool,
    to_lightness: bool,
    invert: bool,
) -> PiStep:
    """A new mask image ``output``: 1 where the target lies in [low, high], 0 elsewhere."""
    if not 0.0 <= low <= high <= 1.0:
        raise ValueError("range_selection: need 0 <= low <= high <= 1")
    params = {
        "lowRange": low,
        "highRange": high,
        "fuzziness": fuzziness,
        "smoothness": smoothness,
        "screening": screening,
        "toLightness": to_lightness,
        "invert": invert,
    }
    return PiStep(step_id, "RangeSelection", params, target, creates=(output,))


def star_mask(
    step_id: str,
    target: str,
    *,
    output: str,
    mode: Literal["StarMask", "StarMaskOverlay"],
    shadows_clipping: float,
    midtones_balance: float,
    highlights_clipping: float,
    wavelet_layers: int,
    structure_contours: bool,
    noise_threshold: float,
    aggregate_structures: bool,
    binarize_structures: bool,
    large_scale_growth: int,
    small_scale_growth: int,
    growth_compensation: int,
    smoothness: int,
    invert: bool,
    truncation: float,
    limit: float,
) -> PiStep:
    """A new star mask image ``output`` of the (stretched) target."""
    params = {
        "shadowsClipping": shadows_clipping,
        "midtonesBalance": midtones_balance,
        "highlightsClipping": highlights_clipping,
        "waveletLayers": wavelet_layers,
        "structureContours": structure_contours,
        "noiseThreshold": noise_threshold,
        "aggregateStructures": aggregate_structures,
        "binarizeStructures": binarize_structures,
        "largeScaleGrowth": large_scale_growth,
        "smallScaleGrowth": small_scale_growth,
        "growthCompensation": growth_compensation,
        "smoothness": smoothness,
        "invert": invert,
        "truncation": truncation,
        "limit": limit,
        "mode": _enum_of("StarMask", mode),
    }
    return PiStep(step_id, "StarMask", params, target, creates=(output,))


def channel_extraction(
    step_id: str,
    target: str,
    *,
    color_space: ColorSpace,
    outputs: tuple[str | None, str | None, str | None],
    sample_format: SampleFormat,
    inherit_astrometric_solution: bool,
) -> PiStep:
    """New gray images of the target's channels in ``color_space``; None skips a channel."""
    ids = [o for o in outputs if o is not None]
    if len(outputs) != 3 or not ids:
        raise ValueError("channel_extraction: give three outputs, at least one not None")
    params = {
        "colorSpace": _enum_of("ChannelExtraction", color_space),
        "channels": [[o is not None, o or ""] for o in outputs],
        "sampleFormat": _enum_of("ChannelExtraction", sample_format),
        "inheritAstrometricSolution": inherit_astrometric_solution,
    }
    return PiStep(step_id, "ChannelExtraction", params, target, creates=tuple(ids))


def channel_combination_in(
    step_id: str,
    *,
    color_space: ColorSpace,
    channels: tuple[str, str, str],
    output: str,
    inherit_astrometric_solution: bool,
) -> PiStep:
    """Combine three gray views, read as the components of ``color_space`` (L*, a*, b* for
    CIELab), into a new RGB image ``output``."""
    if len(channels) != 3 or not all(channels):
        raise ValueError("channel_combination_in: give three view ids")
    params = {
        "colorSpace": _enum_of("ChannelCombination", color_space),
        "channels": [[True, view(c)] for c in channels],
        "inheritAstrometricSolution": inherit_astrometric_solution,
    }
    return PiStep(step_id, "ChannelCombination", params, None, creates=(output,))


def convolution(
    step_id: str,
    target: str,
    *,
    sigma: float,
    shape: float,
    aspect_ratio: float,
    rotation_angle: float,
    mask: str | None,
) -> PiStep:
    """Convolution with PixInsight's parametric (variable-shape) kernel, normalised to unit
    sum; shape 2 is a Gaussian of standard deviation ``sigma`` pixels."""
    params = {
        "mode": _enum_of("Convolution", "Parametric"),
        "sigma": sigma,
        "shape": shape,
        "aspectRatio": aspect_ratio,
        "rotationAngle": rotation_angle,
        "filterSource": "",
        "rescaleHighPass": False,
        "viewId": "",
    }
    return PiStep(step_id, "Convolution", params, target, mask=mask)


def binarize(step_id: str, target: str, *, threshold: float, new_image: str | None) -> PiStep:
    """1 where the target is above ``threshold``, else 0 (PixelMath)."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("binarize: threshold must lie in [0, 1]")
    return pixel_math(
        step_id,
        target,
        expression=f"iif($T > {float(threshold)!r}, 1, 0)",
        symbols="",
        rescale=False,
        truncate=True,
        use_64bit=False,
        new_image=new_image,
        mask=None,
    )


# ---------------------------------------------------------------- background

Correction = Literal["Subtract", "Divide"]


def automatic_background_extractor(
    step_id: str,
    target: str,
    *,
    poly_degree: int,
    box_size: int,
    box_separation: int,
    tolerance: float,
    deviation: float,
    unbalance: float,
    min_box_fraction: float,
    use_brightness_limits: bool,
    min_background: float,
    max_background: float,
    downsample: float,
    correction: Correction,
    normalize: bool,
    model_view: str | None,
) -> PiStep:
    """ABE with a polynomial of ``poly_degree``; the target is replaced by the corrected
    image, and with ``model_view`` the background model is kept as a new image."""
    params = {
        "tolerance": tolerance,
        "deviation": deviation,
        "unbalance": unbalance,
        "minBoxFraction": min_box_fraction,
        "maxBackground": max_background,
        "minBackground": min_background,
        "useBrightnessLimits": use_brightness_limits,
        "polyDegree": poly_degree,
        "boxSize": box_size,
        "boxSeparation": box_separation,
        "modelImageSampleFormat": _enum_of("AutomaticBackgroundExtractor", "ModelFormat_f32"),
        "abeDownsample": downsample,
        "writeSampleBoxes": False,
        "justTrySamples": False,
        "targetCorrection": _enum_of("AutomaticBackgroundExtractor", f"Correction_{correction}"),
        "normalize": normalize,
        "discardModel": model_view is None,
        "replaceTarget": True,
        "correctedImageId": "",
        "correctedImageSampleFormat": _enum_of(
            "AutomaticBackgroundExtractor", "CorrectedFormat_SameAsTarget"
        ),
        "verboseCoefficients": False,
        "compareModel": False,
        "compareFactor": 10.0,
    }
    creates = (model_view,) if model_view is not None else ()
    return PiStep(step_id, "AutomaticBackgroundExtractor", params, target, creates=creates)


def background_neutralization(
    step_id: str,
    target: str,
    *,
    background_view: str | None,
    background_low: float,
    background_high: float,
    background_roi: tuple[int, int, int, int] | None,
    mode: Literal["TargetBackground", "Rescale", "RescaleAsNeeded", "Truncate"],
    target_background: float,
) -> PiStep:
    """BackgroundNeutralization from the background reference (a view, or the target when
    None) between ``background_low`` and ``background_high``."""
    roi = _roi(background_roi)
    params = {
        "backgroundReferenceViewId": view(background_view) if background_view else "",
        "backgroundLow": background_low,
        "backgroundHigh": background_high,
        "useROI": background_roi is not None,
        "roiX0": roi[0],
        "roiY0": roi[1],
        "roiX1": roi[2],
        "roiY1": roi[3],
        "mode": _enum_of("BackgroundNeutralization", mode),
        "targetBackground": target_background,
    }
    return PiStep(step_id, "BackgroundNeutralization", params, target)


# Fresh-instance values of DBE's sample-generation and display settings: they shape how the
# interface places samples and draws them, not the model of samples given here.
_DBE_INTERFACE_1_9_5: Mapping[str, object] = {
    "symmetryCenterX": 0.5,
    "symmetryCenterY": 0.5,
    "tolerance": 0.5,
    "shadowsRelaxation": 3.0,
    "minSampleFraction": 0.05,
    "defaultSampleRadius": 5,
    "samplesPerRow": 10,
    "minWeight": 0.75,
    "sampleColor": 4292927712,
    "selectedSampleColor": 4278255360,
    "selectedSampleFillColor": 0,
    "badSampleColor": 4294901760,
    "badSampleFillColor": 2164195328,
    "axisColor": 4292927712,
}


def dynamic_background_extraction(
    step_id: str,
    target: str,
    *,
    width: int,
    height: int,
    samples: Sequence[tuple[float, float, int, Sequence[float]]],
    derivative_order: int,
    smoothing: float,
    downsample: int,
    correction: Correction,
    normalize: bool,
    model_view: str | None,
) -> PiStep:
    """DBE from samples measured by the caller: (x, y, radius) in pixels of the
    ``width`` x ``height`` target and the background value of each channel there (one
    value for a gray image, three for RGB), all with weight 1. The target is replaced by
    the corrected image; with ``model_view`` the model (downsampled by ``downsample``) is
    kept as a new image."""
    if not samples:
        raise ValueError("dynamic_background_extraction: no samples")
    channels = len(samples[0][3])
    if channels not in (1, 3) or any(len(s[3]) != channels for s in samples):
        raise ValueError(
            "dynamic_background_extraction: every sample needs 1 or 3 values, the same for all"
        )
    data, table = [], []
    for x, y, radius, values in samples:
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f"dynamic_background_extraction: sample ({x}, {y}) outside the image")
        zw = []
        for c in range(3):
            zw += [float(values[c]), 1.0] if c < channels else [0.0, 0.0]
        data.append([x / width, y / height, *zw])
        table.append([float(x), float(y), int(radius), 0, 4, 0, *zw])
    params = {
        "data": data,
        "numberOfChannels": channels,
        "derivativeOrder": derivative_order,
        "smoothing": smoothing,
        "ignoreWeights": False,
        "modelId": model_view or "",
        "modelWidth": 0,
        "modelHeight": 0,
        "downsample": downsample,
        "modelSampleFormat": _enum_of("DynamicBackgroundExtraction", "f32"),
        "targetCorrection": _enum_of("DynamicBackgroundExtraction", correction),
        "normalize": normalize,
        "discardModel": model_view is None,
        "replaceTarget": True,
        "correctedImageId": "",
        "correctedImageSampleFormat": _enum_of("DynamicBackgroundExtraction", "SameAsTarget"),
        "samples": table,
        "imageWidth": int(width),
        "imageHeight": int(height),
        **_DBE_INTERFACE_1_9_5,
    }
    creates = (model_view,) if model_view is not None else ()
    return PiStep(step_id, "DynamicBackgroundExtraction", params, target, creates=creates)


# ---------------------------------------------------------------- colour


def color_calibration(
    step_id: str,
    target: str,
    *,
    white_view: str | None,
    white_low: float,
    white_high: float,
    white_roi: tuple[int, int, int, int] | None,
    structure_detection: bool,
    structure_layers: int,
    noise_layers: int,
    background_view: str | None,
    background_low: float,
    background_high: float,
    background_roi: tuple[int, int, int, int] | None,
) -> PiStep:
    """ColorCalibration from a white reference: out = W_c * (in - B_c) + B_c with the
    factors W and background levels B it prints. Manual white balance is not offered: in
    1.9.5 automation the manual factors were accepted (above 1 refused) but left the
    pixels unchanged (out/in 1.00000 for factors 0.8 and 0.6)."""
    w, b = _roi(white_roi), _roi(background_roi)
    params = {
        "whiteReferenceViewId": view(white_view) if white_view else "",
        "whiteLow": white_low,
        "whiteHigh": white_high,
        "whiteUseROI": white_roi is not None,
        "whiteROIX0": w[0],
        "whiteROIY0": w[1],
        "whiteROIX1": w[2],
        "whiteROIY1": w[3],
        "structureDetection": structure_detection,
        "structureLayers": structure_layers,
        "noiseLayers": noise_layers,
        "manualWhiteBalance": False,
        "manualRedFactor": 1.0,
        "manualGreenFactor": 1.0,
        "manualBlueFactor": 1.0,
        "backgroundReferenceViewId": view(background_view) if background_view else "",
        "backgroundLow": background_low,
        "backgroundHigh": background_high,
        "backgroundUseROI": background_roi is not None,
        "backgroundROIX0": b[0],
        "backgroundROIY0": b[1],
        "backgroundROIX1": b[2],
        "backgroundROIY1": b[3],
        "outputWhiteReferenceMask": False,
        "outputBackgroundReferenceMask": False,
    }
    return PiStep(step_id, "ColorCalibration", params, target)


def scnr(
    step_id: str,
    target: str,
    *,
    amount: float,
    protection: Literal[
        "MaximumMask", "AdditiveMask", "AverageNeutral", "MaximumNeutral", "MinimumNeutral"
    ],
    colour: Literal["Red", "Green", "Blue"],
    preserve_lightness: bool,
    mask: str | None,
) -> PiStep:
    """SCNR: remove the excess of ``colour`` by ``amount`` with the given protection method."""
    params = {
        "amount": amount,
        "protectionMethod": _enum_of("SCNR", protection),
        "colorToRemove": _enum_of("SCNR", colour),
        "preserveLightness": preserve_lightness,
    }
    return PiStep(step_id, "SCNR", params, target, mask=mask)


def color_saturation(
    step_id: str,
    target: str,
    *,
    points: Sequence[Sequence[float]],
    interpolation: Interpolation,
    hue_shift: float,
    mask: str | None,
) -> PiStep:
    """ColorSaturation: ``points`` are (hue, amount) pairs, two or more, hue increasing within
    [0, 1], amount 0 for no change (a flat 0.5 raised HSV saturation by a factor of about 1.47,
    hue kept)."""
    table = [[float(x), float(y)] for x, y in points]
    hues = [p[0] for p in table]
    if len(table) < 2 or hues != sorted(hues) or len(set(hues)) != len(hues):
        raise ValueError("color_saturation: need two or more points with increasing hue")
    if not all(0.0 <= h <= 1.0 for h in hues):
        raise ValueError("color_saturation: hues must lie in [0, 1]")
    params = {
        "HS": table,
        "HSt": _enum_of("ColorSaturation", interpolation),
        "hueShift": hue_shift,
    }
    return PiStep(step_id, "ColorSaturation", params, target, mask=mask)


def saturation_curve(
    step_id: str,
    target: str,
    *,
    points: Sequence[Sequence[float]],
    interpolation: Interpolation,
    mask: str | None,
) -> PiStep:
    """The standard saturation curve: CurvesTransformation's S channel, every other channel
    the identity."""
    return curves_transformation(
        step_id,
        target,
        curves={"S": (points, interpolation)},
        mask=mask,
    )


def assign_icc_profile(step_id: str, target: str, *, profile: str) -> PiStep:
    """Tag the target with ``profile`` (PixInsight's profile description, e.g. the sRGB one)
    without changing pixels."""
    params = {"targetProfile": profile, "mode": _enum_of("AssignICCProfile", "AssignNewProfile")}
    return PiStep(step_id, "AssignICCProfile", params, target)


def icc_profile_transformation(
    step_id: str,
    target: str,
    *,
    profile: str,
    intent: Literal["Perceptual", "Saturation", "RelativeColorimetric", "AbsoluteColorimetric"],
    black_point_compensation: bool,
    floating_point: bool,
) -> PiStep:
    """Convert the pixels from the target's profile to ``profile``."""
    params = {
        "targetProfile": profile,
        "toDefaultProfile": False,
        "renderingIntent": _enum_of("ICCProfileTransformation", intent),
        "useBlackPointCompensation": black_point_compensation,
        "useFloatingPointTransformation": floating_point,
    }
    return PiStep(step_id, "ICCProfileTransformation", params, target)


# ---------------------------------------------------------------- stretches


def generalized_hyperbolic_stretch(
    step_id: str,
    target: str,
    *,
    stretch_type: Literal["GeneralisedHyperbolic", "MidtonesTransfer", "Arcsinh", "Linear"],
    channel: Literal["RGB", "Red", "Green", "Blue", "Lightness", "Saturation", "Colour"],
    inverse: bool,
    stretch_factor: float,
    local_intensity: float,
    symmetry_point: float,
    shadow_protection: float,
    highlight_protection: float,
    black_point: float,
    white_point: float,
    colour_blend: float,
    clip_type: Literal["Clip", "Rescale", "RGBBlend", "RescaleGlobal"],
    use_rgb_working_space: bool,
    mask: str | None,
) -> PiStep:
    """The GeneralizedHyperbolicStretch module: D = ``stretch_factor``, b =
    ``local_intensity``, SP, LP, HP, BP, WP as named."""
    if not 0.0 <= shadow_protection <= symmetry_point <= highlight_protection <= 1.0:
        raise ValueError("generalized_hyperbolic_stretch: need 0 <= LP <= SP <= HP <= 1")
    g = "GeneralizedHyperbolicStretch"
    params = {
        "stretchType": _enum_of(g, f"ST_{stretch_type}"),
        "stretchChannel": _enum_of(g, f"SC_{channel}"),
        "inverse": inverse,
        "stretchFactor": stretch_factor,
        "localIntensity": local_intensity,
        "symmetryPoint": symmetry_point,
        "highlightProtection": highlight_protection,
        "shadowProtection": shadow_protection,
        "blackPoint": black_point,
        "whitePoint": white_point,
        "colourBlend": colour_blend,
        "clipType": _enum_of(g, f"CT_{clip_type}"),
        "useRGBWorkingSpace": use_rgb_working_space,
    }
    return PiStep(step_id, g, params, target, mask=mask)


def arcsinh_stretch(
    step_id: str,
    target: str,
    *,
    stretch: float,
    black_point: float,
    protect_highlights: bool,
    use_rgb_working_space: bool,
) -> PiStep:
    """ArcsinhStretch by ``stretch`` above ``black_point``."""
    params = {
        "stretch": stretch,
        "blackPoint": black_point,
        "protectHighlights": protect_highlights,
        "useRGBWS": use_rgb_working_space,
        "previewClipped": False,
    }
    return PiStep(step_id, "ArcsinhStretch", params, target)


def masked_stretch(
    step_id: str,
    target: str,
    *,
    target_background: float,
    iterations: int,
    clipping_fraction: float,
    background_view: str | None,
    background_low: float,
    background_high: float,
    background_roi: tuple[int, int, int, int] | None,
    mask_type: Literal["Intensity", "Value"],
) -> PiStep:
    """MaskedStretch to ``target_background`` in ``iterations`` steps."""
    roi = _roi(background_roi)
    params = {
        "targetBackground": target_background,
        "numberOfIterations": iterations,
        "clippingFraction": clipping_fraction,
        "backgroundReferenceViewId": view(background_view) if background_view else "",
        "backgroundLow": background_low,
        "backgroundHigh": background_high,
        "useROI": background_roi is not None,
        "roiX0": roi[0],
        "roiY0": roi[1],
        "roiX1": roi[2],
        "roiY1": roi[3],
        "maskType": _enum_of("MaskedStretch", f"MaskType_{mask_type}"),
    }
    return PiStep(step_id, "MaskedStretch", params, target)


def auto_histogram(
    step_id: str,
    target: str,
    *,
    clip_low: tuple[float, float, float] | None,
    clip_high: tuple[float, float, float],
    clip_together: bool,
    target_median: tuple[float, float, float],
    stretch_together: bool,
    method: Literal["Gamma", "MTF"],
) -> PiStep:
    """Clip (fractions of pixels; ``clip_low`` None = no clipping) and stretch each channel's
    median to ``target_median``."""
    low = clip_low or (0.0, 0.0, 0.0)
    params = {
        "clip": clip_low is not None,
        "clipTogether": clip_together,
        "clipLowR": low[0],
        "clipLowG": low[1],
        "clipLowB": low[2],
        "clipHighR": clip_high[0],
        "clipHighG": clip_high[1],
        "clipHighB": clip_high[2],
        "stretch": True,
        "stretchTogether": stretch_together,
        "stretchMethod": _enum_of("AutoHistogram", method),
        "targetMedianR": target_median[0],
        "targetMedianG": target_median[1],
        "targetMedianB": target_median[2],
    }
    return PiStep(step_id, "AutoHistogram", params, target)


# ---------------------------------------------------------------- detail and noise

# Scaling functions as a fresh 1.9.5 instance declares them.
_LINEAR3 = {
    "scalingFunctionData": [0.25, 0.5, 0.25, 0.5, 1, 0.5, 0.25, 0.5, 0.25],
    "scalingFunctionRowFilter": [0.5, 1, 0.5],
    "scalingFunctionColFilter": [0.5, 1, 0.5],
    "scalingFunctionNoiseSigma": [
        0.8003,
        0.2729,
        0.1198,
        0.0578,
        0.0287,
        0.0143,
        0.0072,
        0.0036,
        0.0019,
        0.001,
    ],
    "scalingFunctionName": "Linear Interpolation (3)",
}
_B3_5 = {
    "scalingFunctionData": [
        0.003906,
        0.015625,
        0.023438,
        0.015625,
        0.003906,
        0.015625,
        0.0625,
        0.09375,
        0.0625,
        0.015625,
        0.023438,
        0.09375,
        0.140625,
        0.09375,
        0.023438,
        0.015625,
        0.0625,
        0.09375,
        0.0625,
        0.015625,
        0.003906,
        0.015625,
        0.023438,
        0.015625,
        0.003906,
    ],
    "scalingFunctionRowFilter": [0.0625, 0.25, 0.375, 0.25, 0.0625],
    "scalingFunctionColFilter": [0.0625, 0.25, 0.375, 0.25, 0.0625],
    "scalingFunctionName": "B3 Spline (5)",
}


def _deringing(deringing: tuple[float, float] | None) -> dict[str, object]:
    """The deringing parameters: (dark, bright) amounts, or off with the fresh-instance values."""
    d = deringing or (0.1, 0.0)
    return {"deringing": deringing is not None, "deringingDark": d[0], "deringingBright": d[1]}


def multiscale_linear_transform(
    step_id: str,
    target: str,
    *,
    layers: Sequence[tuple[bool, float, bool, float, float, int]],
    transform: Literal["StarletTransform", "MultiscaleLinearTransform"],
    deringing: tuple[float, float] | None,
    to_luminance: bool,
    to_chrominance: bool,
    linear: bool,
    mask: str | None,
) -> PiStep:
    """``layers``: one row per wavelet layer, smallest first, then the residual:
    (enabled, bias, noise reduction on, threshold, amount, iterations). The starlet uses
    PixInsight's 3x3 linear-interpolation scaling function; noise thresholding and the
    linear mask are off."""
    rows = [
        [bool(e), True, float(b), bool(nr), float(th), float(a), int(it)]
        for e, b, nr, th, a, it in layers
    ]
    if len(rows) < 2:
        raise ValueError("multiscale_linear_transform: give at least one layer and the residual")
    params = {
        "layers": rows,
        "transform": _enum_of("MultiscaleLinearTransform", transform),
        "scaleDelta": 0,
        **_LINEAR3,
        "linearMask": False,
        "linearMaskAmpFactor": 100,
        "linearMaskSmoothness": 1.0,
        "linearMaskInverted": True,
        "linearMaskPreview": False,
        "largeScaleFunction": _enum_of("MultiscaleLinearTransform", "NoFunction"),
        "curveBreakPoint": 0.75,
        "noiseThresholding": False,
        "noiseThresholdingAmount": 1.0,
        "noiseThreshold": 3.0,
        "softThresholding": True,
        "useMultiresolutionSupport": False,
        **_deringing(deringing),
        "outputDeringingMaps": False,
        "lowRange": 0.0,
        "highRange": 0.0,
        "previewMode": _enum_of("MultiscaleLinearTransform", "Disabled"),
        "previewLayer": 0,
        "toLuminance": to_luminance,
        "toChrominance": to_chrominance,
        "linear": linear,
    }
    return PiStep(step_id, "MultiscaleLinearTransform", params, target, mask=mask)


def multiscale_median_transform(
    step_id: str,
    target: str,
    *,
    layers: Sequence[tuple[bool, float, bool, float, float, float]],
    transform: Literal["MultiscaleMedianTransform", "MedianWaveletTransform"],
    median_wavelet_threshold: float,
    to_luminance: bool,
    to_chrominance: bool,
    linear: bool,
    mask: str | None,
) -> PiStep:
    """``layers``: (enabled, bias, noise reduction on, threshold, amount, adaptive) per
    layer, smallest first, then the residual. The linear mask is off."""
    rows = [
        [bool(e), True, float(b), bool(nr), float(th), float(a), float(ad)]
        for e, b, nr, th, a, ad in layers
    ]
    if len(rows) < 2:
        raise ValueError("multiscale_median_transform: give at least one layer and the residual")
    params = {
        "layers": rows,
        "transform": _enum_of("MultiscaleMedianTransform", transform),
        "medianWaveletThreshold": median_wavelet_threshold,
        "scaleDelta": 0,
        "linearMask": False,
        "linearMaskAmpFactor": 100,
        "linearMaskSmoothness": 1.0,
        "linearMaskInverted": True,
        "linearMaskPreview": False,
        "lowRange": 0.0,
        "highRange": 0.0,
        "previewMode": _enum_of("MultiscaleMedianTransform", "Disabled"),
        "previewLayer": 0,
        "toLuminance": to_luminance,
        "toChrominance": to_chrominance,
        "linear": linear,
    }
    return PiStep(step_id, "MultiscaleMedianTransform", params, target, mask=mask)


def hdr_multiscale_transform(
    step_id: str,
    target: str,
    *,
    layers: int,
    iterations: int,
    inverted_iterations: bool,
    overdrive: float,
    median_transform: bool,
    deringing: tuple[float, float] | None,
    midtones_balance: float | None,
    to_intensity: bool,
    to_lightness: bool,
    preserve_hue: bool,
    lightness_mask: bool,
    intensity: float,
    mask: str | None,
) -> PiStep:
    """HDRMT with the B3 spline; ``deringing`` = (small-scale, large-scale) or None;
    ``midtones_balance`` None = automatic."""
    d = deringing or (0.0, 0.25)
    params = {
        "numberOfLayers": layers,
        "numberOfIterations": iterations,
        "invertedIterations": inverted_iterations,
        "overdrive": overdrive,
        "medianTransform": median_transform,
        **_B3_5,
        "deringing": deringing is not None,
        "smallScaleDeringing": d[0],
        "largeScaleDeringing": d[1],
        "outputDeringingMaps": False,
        "midtonesBalanceMode": _enum_of(
            "HDRMultiscaleTransform", "Automatic" if midtones_balance is None else "Manual"
        ),
        "midtonesBalance": 0.5 if midtones_balance is None else midtones_balance,
        "toIntensity": to_intensity,
        "toLightness": to_lightness,
        "preserveHue": preserve_hue,
        "lightnessMask": lightness_mask,
        "intensity": intensity,
    }
    return PiStep(step_id, "HDRMultiscaleTransform", params, target, mask=mask)


def local_histogram_equalization(
    step_id: str,
    target: str,
    *,
    radius: int,
    bins: Literal["Bit8", "Bit10", "Bit12"],
    slope_limit: float,
    amount: float,
    circular_kernel: bool,
    mask: str | None,
) -> PiStep:
    """LocalHistogramEqualization (contrast-limited) over a kernel of ``radius`` pixels."""
    params = {
        "radius": radius,
        "histogramBins": _enum_of("LocalHistogramEqualization", bins),
        "slopeLimit": slope_limit,
        "amount": amount,
        "circularKernel": circular_kernel,
    }
    return PiStep(step_id, "LocalHistogramEqualization", params, target, mask=mask)


def unsharp_mask(
    step_id: str,
    target: str,
    *,
    sigma: float,
    amount: float,
    use_luminance: bool,
    linear: bool,
    deringing: tuple[float, float] | None,
    range_low: float,
    range_high: float,
    mask: str | None,
) -> PiStep:
    """UnsharpMask with a Gaussian of standard deviation ``sigma`` pixels; ``deringing`` is
    (dark, bright) or None."""
    params = {
        "sigma": sigma,
        "amount": amount,
        "useLuminance": use_luminance,
        "linear": linear,
        **_deringing(deringing),
        "outputDeringingMaps": False,
        "rangeLow": range_low,
        "rangeHigh": range_high,
    }
    return PiStep(step_id, "UnsharpMask", params, target, mask=mask)


DECONVOLUTION_WAVELET_ROWS = 5
DECONVOLUTION_UNUSED_ROW = (1.0, 0.7)  # a fresh 1.9.5 instance's rows 3-5


def deconvolution(
    step_id: str,
    target: str,
    *,
    algorithm: Literal["RichardsonLucy", "VanCittert"],
    iterations: int,
    psf_sigma: float,
    psf_shape: float,
    psf_aspect_ratio: float,
    psf_rotation_angle: float,
    regularization: Sequence[tuple[float, float]] | None,
    noise_model: Literal["Gaussian", "Poisson"],
    deringing: tuple[float, float] | None,
    to_luminance: bool,
    range_low: float,
    range_high: float,
    mask: str | None,
) -> PiStep:
    """Deconvolution with a parametric PSF only: the caller passes the PSF it measured
    (sigma in pixels, shape 2 = Gaussian). ``regularization``: (noise threshold, noise
    reduction) per wavelet layer, or None."""
    layers = list(regularization) if regularization else [(3.0, 1.0), (2.0, 0.7)]
    if not 1 <= len(layers) <= DECONVOLUTION_WAVELET_ROWS:
        raise ValueError(f"deconvolution: 1 to {DECONVOLUTION_WAVELET_ROWS} regularization layers")
    # PixInsight's table always has 5 rows and keeps the rows a shorter table leaves out; the
    # rows past numberOfWaveletLayers are unused, so they are written as a fresh instance has them.
    rows = layers + [DECONVOLUTION_UNUSED_ROW] * (DECONVOLUTION_WAVELET_ROWS - len(layers))
    params = {
        "algorithm": _enum_of("Deconvolution", algorithm),
        "numberOfIterations": iterations,
        **_deringing(deringing),
        "deringingSupport": False,
        "deringingSupportAmount": 0.7,
        "deringingSupportViewId": "",
        "toLuminance": to_luminance,
        "psfMode": _enum_of("Deconvolution", "Parametric"),
        "psfSigma": psf_sigma,
        "psfShape": psf_shape,
        "psfAspectRatio": psf_aspect_ratio,
        "psfRotationAngle": psf_rotation_angle,
        "psfMotionLength": 5.0,
        "psfMotionRotationAngle": 0.0,
        "psfViewId": "",
        "psfFFTSizeLimit": 15,
        "useRegularization": regularization is not None,
        "waveletLayers": [[float(t), float(r)] for t, r in rows],
        "noiseModel": _enum_of("Deconvolution", noise_model),
        "numberOfWaveletLayers": len(layers),
        "scalingFunction": _enum_of("Deconvolution", "B3Spline5x5"),
        "convergence": 0.0,
        "rangeLow": range_low,
        "rangeHigh": range_high,
        "iterations": [[0], [0], [0]],
    }
    return PiStep(step_id, "Deconvolution", params, target, mask=mask)


# strength, edge protection, smoothness, maximum iterations, convergence limit (None: off)
TgvChannel = tuple[float, float, float, int, float | None]


def tgv_denoise(
    step_id: str,
    target: str,
    *,
    rgbk_mode: bool,
    lightness: TgvChannel | None,
    chrominance: TgvChannel | None,
    mask: str | None,
) -> PiStep:
    """TGVDenoise; ``lightness`` / ``chrominance`` (None = that part off) are (strength,
    edge protection, smoothness, max iterations, convergence limit or None). No support
    image."""

    def part(p: TgvChannel | None) -> tuple:
        """The values of one part; a fresh instance's values when the part is off."""
        return p if p is not None else (5.0, 0.002, 2.0, 100, None)

    sl, el, ml, il, cl = part(lightness)
    sc, ec, mc, ic, cc = part(chrominance)
    params = {
        "rgbkMode": rgbk_mode,
        "filterEnabledL": lightness is not None,
        "filterEnabledC": chrominance is not None,
        "strengthL": sl,
        "strengthC": sc,
        "edgeProtectionL": el,
        "edgeProtectionC": ec,
        "smoothnessL": ml,
        "smoothnessC": mc,
        "maxIterationsL": il,
        "maxIterationsC": ic,
        "convergenceEnabledL": cl is not None,
        "convergenceEnabledC": cc is not None,
        "convergenceLimitL": cl if cl is not None else 0.004,
        "convergenceLimitC": cc if cc is not None else 0.004,
        "supportEnabled": False,
        "supportViewId": "",
        "supportPreview": False,
        "supportRemovedWaveletLayers": 0,
        "supportShadowsClip": 0.0,
        "supportHighlightsClip": 1.0,
        "supportMidtonesBalance": 0.5,
    }
    return PiStep(step_id, "TGVDenoise", params, target, mask=mask)


def deep_snr(
    step_id: str,
    target: str,
    *,
    linear: bool,
    model: Literal["v1", "v2"],
    amount: float,
    shadows_clipping: float,
    target_background: float,
    mask: str | None,
) -> PiStep:
    """DeepSNR denoising with ``model`` at ``amount``; ``linear`` for unstretched data."""
    params = {
        "linear": linear,
        "model": _enum_of("DeepSNR", model),
        "amount": amount,
        "shadows_clipping": shadows_clipping,
        "target_background": target_background,
    }
    return PiStep(step_id, "DeepSNR", params, target, mask=mask)


# ---------------------------------------------------------------- geometry
#
# Every geometry builder sets ``noGUIMessages`` so PixInsight never asks a question.
# Resolution metadata are fixed at the fresh-instance values.

_RESOLUTION = {"xResolution": 72.0, "yResolution": 72.0, "metric": False, "forceResolution": False}
Interp = Literal[
    "Auto",
    "NearestNeighbor",
    "Bilinear",
    "BicubicSpline",
    "Lanczos3",
    "MitchellNetravaliFilter",
    "CubicBSplineFilter",
]


def _fill(fill: tuple[float, float, float, float]) -> dict[str, float]:
    """The RGBA fill colour parameters of the geometry processes."""
    return {"red": fill[0], "green": fill[1], "blue": fill[2], "alpha": fill[3]}


def integer_resample(
    step_id: str,
    target: str,
    *,
    zoom: int,
    mode: Literal["Average", "Median", "Maximum", "Minimum"],
) -> PiStep:
    """``zoom`` > 0 enlarges by that factor, < 0 reduces by its magnitude (-2: 2x2 binning)."""
    if zoom in (-1, 0, 1):
        raise ValueError("integer_resample: zoom must be <= -2 or >= 2")
    params = {
        "zoomFactor": zoom,
        "downsamplingMode": _enum_of("IntegerResample", mode),
        **_RESOLUTION,
        "gammaCorrection": False,
        "noGUIMessages": True,
    }
    return PiStep(step_id, "IntegerResample", params, target)


def resample(
    step_id: str,
    target: str,
    *,
    width: int,
    height: int,
    interpolation: Interp,
    clamping_threshold: float,
    smoothness: float,
) -> PiStep:
    """Resample to ``width`` x ``height`` pixels."""
    params = {
        "xSize": float(width),
        "ySize": float(height),
        "mode": _enum_of("Resample", "AbsolutePixels"),
        "absoluteMode": _enum_of("Resample", "ForceWidthAndHeight"),
        **_RESOLUTION,
        "interpolation": _enum_of("Resample", interpolation),
        "clampingThreshold": clamping_threshold,
        "smoothness": smoothness,
        "gammaCorrection": False,
        "noGUIMessages": True,
    }
    return PiStep(step_id, "Resample", params, target)


def crop(
    step_id: str,
    target: str,
    *,
    left: int,
    top: int,
    right: int,
    bottom: int,
    fill: tuple[float, float, float, float],
) -> PiStep:
    """Remove ``left``, ``top``, ``right``, ``bottom`` pixels from the sides (a negative
    number adds a margin filled with ``fill`` RGBA). PixInsight's own margins have the
    opposite sign: positive margins enlarge the image."""
    params = {
        "leftMargin": -int(left),
        "topMargin": -int(top),
        "rightMargin": -int(right),
        "bottomMargin": -int(bottom),
        "mode": _enum_of("Crop", "AbsolutePixels"),
        **_RESOLUTION,
        **_fill(fill),
        "noGUIMessages": True,
    }
    return PiStep(step_id, "Crop", params, target)


def fast_rotation(
    step_id: str,
    target: str,
    *,
    mode: Literal["Rotate180", "Rotate90CW", "Rotate90CCW", "HorizontalMirror", "VerticalMirror"],
) -> PiStep:
    """An exact rotation by a multiple of 90 degrees, or a mirror."""
    params = {"mode": _enum_of("FastRotation", mode), "noGUIMessages": True}
    return PiStep(step_id, "FastRotation", params, target)


def rotation(
    step_id: str,
    target: str,
    *,
    angle_deg: float,
    interpolation: Interp,
    clamping_threshold: float,
    smoothness: float,
    fill: tuple[float, float, float, float],
) -> PiStep:
    """Rotate by ``angle_deg`` (PixInsight takes radians, within +-pi)."""
    if not -180.0 <= angle_deg <= 180.0:
        raise ValueError("rotation: angle must lie in [-180, 180] degrees")
    params = {
        "angle": angle_deg * math.pi / 180.0,
        "optimizeFast": True,
        "interpolation": _enum_of("Rotation", interpolation),
        "clampingThreshold": clamping_threshold,
        "smoothness": smoothness,
        "gammaCorrection": False,
        **_fill(fill),
        "noGUIMessages": True,
    }
    return PiStep(step_id, "Rotation", params, target)


def dynamic_crop(
    step_id: str,
    target: str,
    *,
    image_width: int,
    image_height: int,
    center_x: float,
    center_y: float,
    width: float,
    height: float,
    angle_deg: float,
    interpolation: Interp,
    clamping_threshold: float,
    smoothness: float,
    fill: tuple[float, float, float, float],
) -> PiStep:
    """Crop a ``width`` x ``height`` pixel rectangle centred at (``center_x``,
    ``center_y``) in pixel-edge coordinates (centre 600 and height 200 start at row 500),
    rotated by ``angle_deg``."""
    w, h = float(image_width), float(image_height)
    params = {
        "refWidth": int(image_width),
        "refHeight": int(image_height),
        "outWidth": float(width),
        "outHeight": float(height),
        "centerX": center_x / w,
        "centerY": center_y / h,
        "width": width / w,
        "height": height / h,
        "angle": angle_deg * math.pi / 180.0,
        "scaleX": 1.0,
        "scaleY": 1.0,
        "optimizeFast": True,
        "interpolation": _enum_of("DynamicCrop", interpolation),
        "clampingThreshold": clamping_threshold,
        "smoothness": smoothness,
        "gammaCorrection": False,
        **_RESOLUTION,
        **_fill(fill),
        "noGUIMessages": True,
    }
    return PiStep(step_id, "DynamicCrop", params, target)


# ---------------------------------------------------------------- plate solution

# ImageSolver 6.5.0 (PixInsight 1.9.5-1706) SolverConfiguration, every field the solver
# reads; catalogue, catalogue mode, intersection mode and RBF type are set in the script.
IMAGE_SOLVER_6_5_0 = {
    "useActive": True,
    "files": [],
    "vizierServer": "",
    "magnitude": 12.0,
    "autoMagnitude": True,
    "maxIterations": 100,
    "structureLayers": 5,
    "minStructureSize": 0,
    "hotPixelFilterRadius": 1,
    "noiseReductionFilterRadius": 0,
    "sensitivity": 0.5,
    "peakResponse": 0.5,
    "brightThreshold": 3.0,
    "maxStarDistortion": 0.6,
    "autoPSF": False,
    "generateErrorImg": False,
    "showStars": False,
    "showStarMatches": False,
    "showSimplifiedSurfaces": False,
    "showDistortion": False,
    "generateDistortModel": False,
    "distortionCorrection": True,
    "maxSplinePoints": 4000,
    "splineOrder": 2,
    "splineSmoothing": 0.005,
    "enableSimplifier": True,
    "simplifierRejectFraction": 0.10,
    "recursiveSplines": False,
    "outlierDetectionRadius": 160,
    "outlierDetectionMinThreshold": 4.0,
    "outlierDetectionSigma": 5.0,
    "outSuffix": "_ast",
    "projection": 0,
    "projectionOriginMode": 0,
    "restrictToHQStars": False,
    "tryApparentCoordinates": True,
    "tryExhaustiveInitialAlignment": False,
}

# Recommended values of ``solve``'s ``min_stars``, ``max_rms_px`` and ``tolerance_arcsec``.
# Soundness limits with a margin: on a 24-Mpx deep field (L and RGB), a narrowband field and two
# mosaics every sound solve matched at least 981 stars at an RMS of at most 0.53 px (the largest
# RMS on a 96-Mpx dense star field with 35 000 matched stars).
SOLVE_MIN_STARS = 300
SOLVE_MAX_RMS_PX = 0.75
SOLVE_GRID_ARCSEC = 1.0
GAIA_EPOCH_JD = 2457389.0  # Gaia DR3 reference epoch, 2016.0
SOLVE_NO_DATE = "no observation date: solved at the catalogue epoch"
SOLVE_DISAGREES = "the engine's solution disagrees with Gaia; trust=pixinsight keeps PixInsight's"
_SOLVE_BODY = """%(preamble)s
var w = ctx.target.window, v = w.mainView;
if (!w.hasAstrometricSolution) throw new Error(v.id + " has no seed solution");
var S = new ImageSolver(), c = S.solverCfg, cfg = %(cfg)s;
for (var k in cfg) {
   if (!(k in c)) throw new Error("ImageSolver has no setting " + k);
   c[k] = cfg[k];
}
c.catalogMode = CatalogMode.LocalXPSDServer;
c.catalog = "GaiaDR3_XPSD";
c.intersectionMode = IntersectionMode.Automatic;
c.rbfType = RadialBasisFunction.DDMThinPlateSpline;
S.metadata.ExtractMetadata(w);
if (S.metadata.ref_I_G == null) throw new Error("the seed solution of " + v.id + " was not read");
S.metadata.observationTime = %(jd)r;
S.metadata.ensureValidReferenceSystemForSolution();
S.solveImage(w);
if (!w.hasAstrometricSolution) throw new Error("ImageSolver left no solution on " + v.id);
if (!v.hasProperty("AstrometricSolution:ControlPoints:Image"))
   throw new Error("the solution of " + v.id + " has no distortion model");
function sep(p, ra, dec) {
   var dra = ((p.x - ra) %% 360 + 540) %% 360 - 180;
   return 3600 * Math.sqrt(Math.pow(dra * Math.cos(dec * Math.PI / 180), 2) +
      Math.pow(p.y - dec, 2));
}
// soundness: the matched stars (the solution's control points) and their RMS in pixels
var I = v.propertyValue("AstrometricSolution:ControlPoints:Image"),
    C = v.propertyValue("AstrometricSolution:ControlPoints:Celestial"), n = I.rows, ss = 0;
var scale = 3600 * S.metadata.resolution;
for (var j = 0; j < n; ++j) {
   var pj = w.imageToCelestial(I.at(j, 0), I.at(j, 1));
   if (pj == null) throw new Error("imageToCelestial failed at matched star " + j);
   ss += Math.pow(sep(pj, C.at(j, 0), C.at(j, 1)), 2);
}
var rms = n ? Math.sqrt(ss / n) / scale : Infinity;
var out = { stars: String(n), rms_px: rms.toFixed(3), scale_arcsec: scale.toFixed(4),
   catalog: String(v.propertyValue("AstrometricSolution:Catalog")), trust: %(trust)s,
   epoch: %(epoch)s };
function fail(msg) { var e = new Error(msg); e.captured = out; throw e; }
if (n < %(min_stars)d || !(rms <= %(max_rms)r))
   fail("unsound solve of " + v.id + ": " + n + " matched stars (at least %(min_stars)d), RMS " +
      rms.toFixed(3) + " px (at most %(max_rms)r)");
// agreement with the engine's solution at the check points
var pts = %(points)s, worst = -1, at = -1, all = [];
for (var i = 0; i < pts.length; ++i) {
   var q = pts[i], p = w.imageToCelestial(q[0], q[1]);
   if (p == null) throw new Error("imageToCelestial failed at check point " + i);
   var d = sep(p, q[2], q[3]);
   all.push(d.toFixed(3));
   if (d > worst) { worst = d; at = i; }
}
out.solve_vs_engine_arcsec = worst.toFixed(4); out.worst_point = String(at);
out.worst_xy = pts[at][0].toFixed(1) + " " + pts[at][1].toFixed(1);
out.arcsec = all.join(" "); out.points = String(pts.length);
out.engine_disagrees = worst > %(tol)r ? "yes" : "no";
if (worst > %(tol)r && %(trust)s != "pixinsight")
   fail("sound solve of " + v.id + " (" + n + " stars, RMS " + rms.toFixed(3) +
      " px) but the grid is " + worst.toFixed(3) + " arcsec from the engine's solution at point " +
      at + " (tolerance %(tol)r): " + %(disagrees)s);
return out;
"""


def solve(
    step_id: str,
    target: str,
    *,
    install_dir: Path,
    observation_jd: float | None,
    check_points: Sequence[Mapping[str, float]],
    min_stars: int,
    max_rms_px: float,
    tolerance_arcsec: float,
    trust: Literal["engine", "pixinsight"],
) -> PiStep:
    """Plate-solve ``target`` in place with PixInsight's own ImageSolver, included in
    library mode: seeded from the view's current (TAN) solution, local Gaia DR3 (XPSD) as the
    catalogue, distortion correction on, no network, no dialog, no saved settings. Run
    ``gaia_configure(release="DR3", ...)`` first; solve after geometry steps (they drop the
    solution) and before any step that uses coordinates.

    The solve is sound with at least ``min_stars`` matched stars at an RMS of at most
    ``max_rms_px`` (recommended: ``SOLVE_MIN_STARS``, ``SOLVE_MAX_RMS_PX``); an unsound or
    failed solve always fails the step, with no fallback to the seed. A sound solve is then
    compared with the engine's solution at ``check_points`` (PixInsight image coordinates
    with the engine's RA/Dec, as ``pixels.wcs_check_points`` gives them). With
    ``trust="engine"`` the step fails when any point differs by more than
    ``tolerance_arcsec`` (recommended: ``SOLVE_GRID_ARCSEC``); with ``trust="pixinsight"`` it
    passes and keeps PixInsight's solution, and ``captured["engine_disagrees"]`` says whether
    they differed.

    What ``captured`` holds depends on how far the step got. A step that fails before the
    soundness check or fails to convert a check point captures nothing (the solve itself
    failed, left no solution or no distortion model, or PixInsight could not convert a matched
    star or check point to RA/Dec). An unsound solve captures ``stars``,
    ``rms_px``, ``scale_arcsec``, ``catalog``, ``trust`` and ``epoch``. A sound solve adds the
    comparison: ``solve_vs_engine_arcsec`` (the worst point), ``worst_point``, ``worst_xy``,
    ``arcsec`` (every point), ``points`` and ``engine_disagrees``; these are all a step that
    fails on the disagreement captures, and a step that passes also captures ``solver_rms``
    and ``magnitude`` from the console. ``rms_px`` is the solution's RMS at its matched
    stars (its control points) in pixels; it equalled the solver's own final "RMS error" to
    0.003 px on every field measured. Gaia positions are moved to ``observation_jd``, so an
    epoch far from the true one raises it (L of a 24-Mpx deep field: 0.176 px at the
    observation date, 0.308 px at 2016.0). None (a master without a recorded date) solves at
    the catalogue epoch, 2016.0, and ``captured["epoch"]`` says so."""
    library = Path(install_dir) / "src" / "scripts" / "ImageSolver" / "ImageSolver.js"
    if not library.is_absolute():
        raise ValueError(f"solve: install_dir must be absolute: {install_dir}")
    if '"' in str(library) or "\n" in str(library):
        raise ValueError("solve: install_dir may not contain quotes or line breaks")
    if observation_jd is not None and not (2_400_000.0 < float(observation_jd) < 2_500_000.0):
        raise ValueError(f"solve: observation_jd {observation_jd!r} is not a Julian date")
    if not (float(tolerance_arcsec) > 0 and float(max_rms_px) > 0 and int(min_stars) >= 6):
        raise ValueError(
            "solve: tolerance_arcsec and max_rms_px must be positive, min_stars at least 6"
        )
    if trust not in ("engine", "pixinsight"):
        raise ValueError(f"solve: trust must be 'engine' or 'pixinsight', not {trust!r}")
    rows = []
    for p in check_points:
        if set(p) != {"x", "y", "ra_deg", "dec_deg"}:
            raise ValueError(f"solve: a check point needs exactly x, y, ra_deg, dec_deg: {p}")
        rows.append([float(p[k]) for k in ("x", "y", "ra_deg", "dec_deg")])
    if not rows:
        raise ValueError("solve: no check points")
    preamble = "\n".join(
        PREAMBLE_MARKER + line
        for line in (
            "#engine v8",  # ImageSolver needs the V8 JavaScript engine; it does not load without it
            "#define USE_SOLVER_LIBRARY true",
            '#define SETTINGS_MODULE "AstroRsiSolver"',
            f'#include "{library}"',
        )
    )
    body = _SOLVE_BODY % {
        "preamble": preamble,
        "cfg": json.dumps(IMAGE_SOLVER_6_5_0),
        "jd": GAIA_EPOCH_JD if observation_jd is None else float(observation_jd),
        "epoch": json.dumps(
            SOLVE_NO_DATE if observation_jd is None else f"JD {float(observation_jd)!r}"
        ),
        "points": json.dumps(rows),
        "tol": float(tolerance_arcsec),
        "min_stars": int(min_stars),
        "max_rms": float(max_rms_px),
        "trust": json.dumps(trust),
        "disagrees": json.dumps(SOLVE_DISAGREES),
    }
    capture = {
        "solver_rms*": r"RMS error \.+ ([0-9.]+ px \(\d+ stars\))",
        "magnitude": r"limit magnitude of ([0-9.]+)",
    }
    return PiStep(step_id, "script", {}, target, capture=capture, script=body)


# Every process a builder here (or ``export.save_tiff16``) runs; ``doctor`` lists the ones
# ``verified.json`` does not record as proven on the installed PixInsight.
PROCESSES = (
    "BlurXTerminator",
    "NoiseXTerminator",
    "StarXTerminator",
    "GradientCorrection",
    "Gaia",
    "SpectrophotometricColorCalibration",
    "SpectrophotometricFluxCalibration",
    "MultiscaleGradientCorrection",
    "ChannelCombination",
    "LRGBCombination",
    "HistogramTransformation",
    "CurvesTransformation",
    "PixelMath",
    "RangeSelection",
    "StarMask",
    "ChannelExtraction",
    "Convolution",
    "AutomaticBackgroundExtractor",
    "DynamicBackgroundExtraction",
    "BackgroundNeutralization",
    "ColorCalibration",
    "SCNR",
    "ColorSaturation",
    "AssignICCProfile",
    "ICCProfileTransformation",
    "GeneralizedHyperbolicStretch",
    "ArcsinhStretch",
    "MaskedStretch",
    "AutoHistogram",
    "MultiscaleLinearTransform",
    "MultiscaleMedianTransform",
    "HDRMultiscaleTransform",
    "LocalHistogramEqualization",
    "UnsharpMask",
    "Deconvolution",
    "TGVDenoise",
    "DeepSNR",
    "IntegerResample",
    "Resample",
    "Crop",
    "DynamicCrop",
    "FastRotation",
    "Rotation",
    "ImageSolver (solve)",
    "TIFF export (save_tiff16)",
)
