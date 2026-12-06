"""The configuration file and what doctor reports about a machine."""

import json
import plistlib
from pathlib import Path

import pytest

from astro_rsi.pi.config import ConfigError, parse_config
from astro_rsi.pi.doctor import doctor
from astro_rsi.pi.steps import PROCESSES

ROOT = Path(__file__).resolve().parents[1]

# The module files of a PixInsight 1.9.5 installation that the builders use, by folder.
INSTALLED_MODULES = {
    "bin": (
        "ArcsinhStretch BackgroundModelization ColorCalibration ColorManagement ColorSpaces "
        "Convolution Deconvolution FITS Gaia GeneralizedHyperbolicStretch Geometry "
        "GradientCorrection ImageCalibration IntensityTransformations LocalHistogramEqualization "
        "MaskGeneration MultiscaleProcessing NoiseReduction PixelMath RCAstroSuite TGV TIFF"
    ).split(),
    "MacOS": ["DeepSNR"],
}


def good(tmp: Path) -> dict:
    return {
        "pixinsight_app": str(tmp / "PI" / "PixInsight.app"),
        "gaia_dr3_files": [str(tmp / "g1.xpsd")],
        "gaia_dr3sp_files": [str(tmp / "gs1.xpsd")],
        "mars_files": [str(tmp / "m.xmars")],
        "filter_curves": {"R": "Curve R"},
        "qe_curve": "QE",
        "white_reference": "White",
        "rcastro_dir": str(tmp / "rc"),
    }


def test_example_config_parses():
    cfg = parse_config(json.loads((ROOT / "config.example.json").read_text()))
    assert cfg.executable.name == "PixInsight"
    assert cfg.rcastro_settings.name == "rc-astro.cfg"
    assert (cfg.other_pixinsight_wait_seconds, cfg.settings_quiet_seconds) == (600.0, 60.0)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d.update(extra=1), "unknown keys"),
        (lambda d: d.pop("qe_curve"), "missing keys"),
        (lambda d: d.update(pixinsight_app="relative/PixInsight.app"), "absolute"),
        (lambda d: d.update(pixinsight_app="/Applications/PixInsight"), ".app bundle"),
        (lambda d: d.update(gaia_dr3_files="/one/file"), "list of paths"),
        (lambda d: d.update(mars_files=[3]), "mars_files[0]"),
        (lambda d: d.update(filter_curves={"R": ""}), "filter_curves"),
        (lambda d: d.update(white_reference=" "), "white_reference"),
        (lambda d: d.update(other_pixinsight_wait_seconds=-1), "other_pixinsight_wait_seconds"),
        (lambda d: d.update(other_pixinsight_wait_seconds=3600), "other_pixinsight_wait_seconds"),
        (lambda d: d.update(settings_quiet_seconds="60"), "settings_quiet_seconds"),
    ],
)
def test_config_validation_errors(tmp_path, change, message):
    data = good(tmp_path)
    parse_config(data)  # the unchanged input is valid
    change(data)
    with pytest.raises(ConfigError, match=message.replace("[", r"\[").replace("]", r"\]")):
        parse_config(data)


def fake_install(tmp: Path) -> dict:
    data = good(tmp)
    app = Path(data["pixinsight_app"])
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "PixInsight").write_text("#!/bin/sh\n")
    with open(app / "Contents" / "Info.plist", "wb") as fh:
        plistlib.dump({"CFBundleShortVersionString": "9.9.9", "CFBundleVersion": "9.9.9 Test"}, fh)
    for folder, names in INSTALLED_MODULES.items():
        (app.parent / folder).mkdir()
        for name in names:
            (app.parent / folder / f"{name}-pxm.dylib").write_bytes(b"")
    (app.parent / "library").mkdir()
    (app.parent / "library" / "filters.xspd").write_text(
        '<Filter name="Curve R" data="1,1"/>\n<Filter name="QE" data="1,1"/>\n'
    )
    (app.parent / "library" / "white-references.xspd").write_text(
        '<WhiteRef name="White" data="1,1"/>'
    )
    for f in ("g1.xpsd", "gs1.xpsd", "m.xmars"):
        (tmp / f).write_bytes(b"")
    rc = tmp / "rc"
    for tool in ("BlurXTerminator.5", "NoiseXTerminator.3", "StarXTerminator.11"):
        (rc / f"{tool}.mlpackage").mkdir(parents=True)
    return data


def test_doctor_checks_a_module_for_every_process_a_builder_runs():
    from astro_rsi.pi.doctor import OPTIONAL_MODULES, RCASTRO_MODELS, SHIPPED_MODULES

    named = {p for ps in SHIPPED_MODULES.values() for p in ps} | set(RCASTRO_MODELS)
    named |= {process for process, _ in OPTIONAL_MODULES.values()}
    assert set(PROCESSES) - named == {"ImageSolver (solve)"}  # a script, not a module


def test_doctor_reports_what_is_missing(tmp_path):
    data = fake_install(tmp_path)
    (Path(data["pixinsight_app"]).parent / "bin" / "Gaia-pxm.dylib").unlink()
    (tmp_path / "m.xmars").unlink()
    data["qe_curve"] = "No Such Curve"
    report = doctor(parse_config(data))
    text = report.to_text()
    assert not report.ok
    assert "module Gaia missing" in text
    assert "MARS file missing" in text
    assert "'No Such Curve'" in text and "doctor: PROBLEMS" in text
    assert (
        "rc-astro.cfg absent: sessions that run BlurXTerminator" in text
    )  # fake_install writes none
    assert sorted(p.name for p in (tmp_path / "rc").iterdir()) == [
        "BlurXTerminator.5.mlpackage",
        "NoiseXTerminator.3.mlpackage",
        "StarXTerminator.11.mlpackage",
    ]
