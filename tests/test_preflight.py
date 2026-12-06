"""The preflight report: its sections, and the warnings each defect raises."""

from __future__ import annotations

import pytest
from astropy.io import fits
from synth_masters import build_engine_dir

from astro_rsi.conditions import measure_conditions
from astro_rsi.handoff import read_handoff
from astro_rsi.preflight import preflight


def _report(root):
    handoff = read_handoff(root)
    return preflight(handoff, measure_conditions(handoff))


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    return _report(
        build_engine_dir(
            tmp_path_factory.mktemp("clean") / "out",
            filters=("L", "R", "G", "B"),
            theta_deg=-30,
            sip=False,
            fwhm=3.0,
        )
    )


def test_a_clean_input_has_no_warnings(clean):
    assert clean.warnings == ()
    text = clean.to_markdown()
    assert "| L | luminance | 1.67 | 20 |" in text
    assert "rows reversed for PixInsight" in text  # CD1_2 < 0
    assert "Sampling: critical" in text and "Grid: every channel" in text
    assert "## Warnings\n\n- none" in text
    assert clean.facts["flip_rows"] == {"B": True, "G": True, "L": True, "R": True}
    assert clean.facts["channel_set"] == "LRGB" and clean.facts["same_grid"] is True
    assert all(v < 1e-3 for v in clean.facts["tan_residual_arcsec"].values())


@pytest.mark.parametrize("gain, warned", [(1.0, False), (2.5, True)])
def test_a_large_sip_residual_is_warned(tmp_path, gain, warned):
    # The synthetic SIP leaves ~1.4 arcsec between the TAN fit and the full solution at 1 arcsec/px;
    # 2.5x the distortion leaves ~3.5 arcsec. Only above 2 arcsec is it a warning.
    root = build_engine_dir(tmp_path / "s", filters=("L",), sip=True, cube=False)
    with fits.open(root / "L.fits", mode="update", memmap=False) as hdul:
        for k in [k for k in hdul[0].header if k[:2] in ("A_", "B_") and not k.endswith("ORDER")]:
            hdul[0].header[k] *= gain
    report = _report(root)
    assert (
        any("TAN-only WCS PixInsight reads is off by up to" in w for w in report.warnings) is warned
    )
    assert (report.facts["tan_residual_arcsec"]["L"] > 2.0) is warned


def test_mosaic_defects_are_warned(tmp_path):
    report = _report(
        build_engine_dir(tmp_path / "m", filters=("R", "G", "B"), mosaic=True, nan_border=60)
    )
    text = " ".join(report.warnings)
    assert "No integration-time metadata for B, G, R" in text
    assert "hold no data" in text
    assert report.facts["is_mosaic"] is True


def test_a_grid_mismatch_is_warned(tmp_path):
    report = _report(
        build_engine_dir(tmp_path / "g", filters=("L", "R"), shapes={"R": (500, 768)}, cube=False)
    )
    assert any("not on one grid" in w for w in report.warnings)


def test_too_few_stars_are_warned(tmp_path):
    report = _report(build_engine_dir(tmp_path / "n", filters=("L",), n_stars=10, cube=False))
    assert any("L: no FWHM" in w for w in report.warnings)
    assert "Sampling: unknown" in report.to_markdown()


def test_a_noise_outlier_is_warned(tmp_path):
    report = _report(build_engine_dir(tmp_path / "o", noise_factor={"B": 5.0}, cube=False))
    assert [w for w in report.warnings if "sky noise" in w] == [
        next(w for w in report.warnings if w.startswith("B: sky noise"))
    ]
