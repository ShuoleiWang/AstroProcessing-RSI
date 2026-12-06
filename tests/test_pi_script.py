"""Rendering a session into one PixInsight script: determinism, encoding and refusals."""

import json
import math
from pathlib import Path

import pytest

from astro_rsi.contracts import PiSession, PiStep
from astro_rsi.pi.script import render_session
from astro_rsi.pi.steps import (
    blur_xterminator,
    curves_transformation,
    lrgb_combination,
    pixel_math,
)

RESULT = Path("/work/result.json")


def embedded(script: str) -> dict:
    head = "var ASTRO_RSI_SESSION = "
    start = script.index(head) + len(head)
    end = script.index(";\n\n", start)
    return json.loads(script[start:end])


def session(**kw) -> PiSession:
    bxt = blur_xterminator(
        "bxt",
        "L",
        ml_version=5,
        correct_only=True,
        sharpen_stars=0.1,
        adjust_star_halos=0.0,
        sharpen_nonstellar=0.0,
        auto_nonstellar_psf=True,
        nonstellar_diameter=0.0,
        lunar_planetary=False,
        overlap=0.2,
    )
    curves = curves_transformation(
        "sat", "RGB", curves={"S": ([[0, 0], [0.3, 0.4], [1, 1]], "AkimaSubsplines")}, mask="m"
    )
    lrgb = lrgb_combination(
        "lrgb",
        "RGB",
        luminance="L",
        lightness=0.5,
        saturation=0.45,
        clip_highlights=True,
        noise_reduction=None,
        inherit_astrometric_solution=True,
    )
    base = dict(
        opens={"L": Path("/data/L.fits"), "RGB": Path("/data/RGB.fits"), "m": Path("/data/m.fits")},
        steps=(bxt, curves, lrgb),
        saves={"RGB": Path("/out/RGB.fits")},
        timeout_seconds=60,
    )
    base.update(kw)
    return PiSession(**base)


def test_rendering_is_deterministic_and_holds_every_parameter():
    s = session()
    a, b = render_session(s, RESULT), render_session(s, RESULT)
    assert a == b
    obj = embedded(a)
    assert obj["result_path"] == str(RESULT)
    steps = {st["id"]: st for st in obj["steps"]}
    # BlurXTerminator's parameters, in the order a fresh instance declares them
    assert tuple(steps["bxt"]["params"]) == (
        "ml_version",
        "correct_only",
        "sharpen_stars",
        "adjust_star_halos",
        "nonstellar_diameter",
        "auto_nonstellar_psf",
        "sharpen_nonstellar",
        "lunar_planetary",
        "overlap",
    )
    for step in s.steps:
        assert set(steps[step.id]["params"]) == set(step.params)
    assert steps["sat"]["mask"] == "m"
    assert "astroRsiRun(ASTRO_RSI_SESSION);" in a and "function astroRsiRunStep" in a


def test_awkward_strings_and_paths_survive():
    nasty = 'a "quoted" \\back\\slash \u2028 星 </script>'
    step = pixel_math(
        "pm",
        "L",
        expression=nasty,
        symbols="k = 1",
        rescale=False,
        truncate=True,
        use_64bit=False,
        new_image=None,
        mask=None,
    )
    out = Path("/out/数据 'x\" \\y.fits")
    s = session(steps=(step,), saves={"L": out})
    text = render_session(s, RESULT)
    assert text.isascii()  # every non-ASCII character is escaped in the JSON
    obj = embedded(text)
    assert obj["steps"][0]["params"]["expression"] == nasty
    assert obj["saves"] == [["L", str(out)]]


@pytest.mark.parametrize(
    "kw, message",
    [
        (dict(opens={"L": Path("relative.fits")}), "absolute"),
        (dict(saves={"L": Path("out.fits")}), "absolute"),
        (dict(steps=(PiStep("x", "PixelMath", {"a": math.nan}, "L"),)), "non-finite"),
        (dict(steps=(PiStep("x", "PixelMath", {"a": {"k": 1, "j": 2}}, "L"),)), "single-key"),
        (
            dict(steps=(PiStep("x", "PixelMath", {}, "L"), PiStep("x", "PixelMath", {}, "L"))),
            "unique",
        ),
        (dict(steps=(PiStep("wcs:L", "PixelMath", {}, "L"),)), "may not start with 'wcs:'"),
        (dict(steps=(PiStep("x", "script", {}, None),)), "needs a body"),
        (dict(steps=(PiStep("x", "PixelMath", {"$creates": ["A"]}, "L"),)), "may not start with"),
        (dict(steps=(PiStep("x", "PixelMath", {}, "L", creates=("A", "A")),)), "distinct"),
        (
            dict(
                steps=(PiStep("x", "script", {}, None, script="// astro-rsi-preamble: var a = 1;"),)
            ),
            "#engine, #define or #include",
        ),
        (
            dict(
                steps=(
                    PiStep("x", "script", {}, None, script="// astro-rsi-preamble: #engine v8"),
                    PiStep("y", "script", {}, None, script="// astro-rsi-preamble: #engine js"),
                )
            ),
            "different script engines",
        ),
    ],
)
def test_bad_sessions_are_refused(kw, message):
    render_session(session(), RESULT)  # the base session renders
    with pytest.raises(ValueError, match=message):
        render_session(session(**kw), RESULT)


def test_wcs_checks_are_validated_and_embedded():
    pts = [{"x": 1, "y": 2, "ra_deg": 150.0, "dec_deg": 4.0}]
    obj = embedded(render_session(session(), RESULT, {"L": pts}, 1.5))
    assert obj["wcs_checks"] == [["L", [{"x": 1.0, "y": 2.0, "ra_deg": 150.0, "dec_deg": 4.0}]]]
    assert obj["wcs_tolerance_arcsec"] == 1.5
    with pytest.raises(ValueError, match="does not open"):
        render_session(session(), RESULT, {"nope": pts})
    with pytest.raises(ValueError, match="exactly x, y"):
        render_session(session(), RESULT, {"L": [{"x": 1, "y": 2}]})
    with pytest.raises(ValueError, match="relative|absolute"):
        render_session(session(), Path("result.json"))
