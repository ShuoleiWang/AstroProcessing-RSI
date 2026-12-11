"""The command line: every command ends with one conclusion line and the documented exit code."""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from synth_display import sky
from synth_masters import build_engine_dir

from astro_rsi import __version__, cli
from astro_rsi.pi.config import CONFIG_ENV

PIXEL_SCALE = "0.65"


def last_line(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out.strip().splitlines()[-1]


def write_tiff(path: Path, rgb: np.ndarray) -> Path:
    """A 16-bit RGB TIFF of a display image in [0, 1]."""
    tifffile.imwrite(path, np.rint(np.clip(rgb, 0, 1) * 65535).astype(np.uint16), photometric="rgb")
    return path


@pytest.fixture
def clean_picture(tmp_path: Path) -> Path:
    return write_tiff(tmp_path / "clean.tif", sky(320, 320))


@pytest.fixture
def crushed_picture(tmp_path: Path) -> Path:
    """A picture with a block of pure black: a crushed shadow that ``black_clip`` vetoes. The
    block holds fewer pixels than the darkest 0.1 %, so the ``black_clip:p0.1`` level stays on
    the sky and only ``black_clip`` vetoes."""
    rgb = sky(320, 320)
    rgb[100:108, 100:108] = 0.0
    return write_tiff(tmp_path / "crushed.tif", rgb)


# --------------------------------------------------------------------------
# The command line itself
# --------------------------------------------------------------------------


def test_version_is_the_installed_package_version(capsys):
    assert cli.main(["--version"]) == cli.EXIT_OK
    assert capsys.readouterr().out == f"astro-rsi {__version__}\n"
    assert importlib.metadata.version("astro-rsi") == __version__


@pytest.mark.parametrize("argv", [[], ["bogus"], ["gates"], ["preflight"]])
def test_a_missing_or_unknown_command_is_a_usage_error(argv, capsys):
    assert cli.main(argv) == cli.EXIT_USAGE
    assert last_line(capsys) == "astro-rsi: usage error"


# --------------------------------------------------------------------------
# doctor
# --------------------------------------------------------------------------


def test_doctor_lists_what_a_machine_lacks(tmp_path, monkeypatch, capsys):
    (tmp_path / "rcastro").mkdir()
    config = {
        "pixinsight_app": str(tmp_path / "PixInsight.app"),
        "rcastro_dir": str(tmp_path / "rcastro"),
        "gaia_dr3_files": [],
        "gaia_dr3sp_files": [],
        "mars_files": [],
        "filter_curves": {"L": "Example L curve"},
        "qe_curve": "Example sensor",
        "white_reference": "Example white",
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv(CONFIG_ENV, str(path))
    assert cli.main(["doctor"]) == cli.EXIT_FAILED
    out = capsys.readouterr().out
    assert "PROBLEM: no Gaia DR3 files configured" in out
    assert out.strip().splitlines()[-1].startswith("doctor: PROBLEMS (")


# --------------------------------------------------------------------------
# preflight
# --------------------------------------------------------------------------


def test_preflight_prints_the_report_and_counts_its_warnings(tmp_path, capsys):
    engine = build_engine_dir(tmp_path / "engine", filters=("R", "G", "B"), cube=False)
    assert cli.main(["preflight", str(engine)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith("# Preflight\n")
    assert "Target: Example Field; channel set RGB; single field." in out
    assert "## Warnings\n\n- none" in out
    assert out.strip().splitlines()[-1] == "preflight done: 0 warning(s)"


def test_preflight_reads_loose_masters_under_the_tokens_given(tmp_path, capsys):
    folder = build_engine_dir(
        tmp_path / "loose", filters=("R", "G"), receipt=False, cube=False, n_stars=60
    )
    argv = ["preflight", str(folder), "--loose-masters", "--channel", "R.fits=OIII"]
    assert cli.main([*argv, "--channel", "G.fits=Ha"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "channel set HOO" in out and "| OIII | narrowband |" in out
    assert "Masters: loose masters, no engine receipt" in out
    section = out.split("## Warnings\n\n", 1)[1]
    warnings = [line for line in section.splitlines() if line.startswith("- ")]
    assert any("provenance unknown" in w for w in warnings)
    assert out.strip().splitlines()[-1] == f"preflight done: {len(warnings)} warning(s)"


# --------------------------------------------------------------------------
# gates
# --------------------------------------------------------------------------


def test_gates_without_a_veto_exit_zero(clean_picture, capsys):
    assert cli.main(["gates", str(clean_picture), "--pixel-scale", PIXEL_SCALE]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "| gate | verdict | value | allowed | samples | detail |" in out
    assert "| black_clip | NO_VETO |" in out
    line = out.strip().splitlines()[-1]
    assert line.startswith("gates: 0 veto(es) of ") and line.endswith("; no veto is not approval")


def test_gates_with_a_veto_exit_two_and_name_it(crushed_picture, capsys):
    code = cli.main(["gates", str(crushed_picture), "--pixel-scale", PIXEL_SCALE])
    out = capsys.readouterr().out
    assert code == cli.EXIT_VETOED
    assert "| black_clip | VETO |" in out
    line = out.strip().splitlines()[-1]
    assert line.startswith("gates: 1 veto(es) of ") and line.endswith("(black_clip)")


def test_a_ranged_value_that_cannot_be_measured_is_not_cleared(tmp_path, capsys):
    """A picture too small for the clipping gates: no veto, but nothing was cleared either."""
    import numpy as np
    import tifffile

    tiny = tmp_path / "tiny.tif"
    tifffile.imwrite(tiny, np.full((40, 40, 3), 6000, np.uint16), photometric="rgb")
    code = cli.main(["gates", str(tiny), "--pixel-scale", PIXEL_SCALE])
    out = capsys.readouterr().out
    assert code == cli.EXIT_UNJUDGED
    assert "| black_clip | NOT_MEASURED |" in out
    line = out.strip().splitlines()[-1]
    assert line.startswith("gates: 0 veto(es) of ")
    assert "has a range but could not be measured: black_clip" in line
    assert "no veto is not approval" not in line


def test_an_authors_range_changes_the_verdict(crushed_picture, tmp_path, capsys):
    ranges = tmp_path / "ranges.json"
    ranges.write_text(json.dumps({"black_clip": {"high": 0.5, "unit": "fraction"}}))
    argv = ["gates", str(crushed_picture), "--pixel-scale", PIXEL_SCALE, "--ranges", str(ranges)]
    assert cli.main(argv) == cli.EXIT_OK
    assert "| black_clip | NO_VETO |" in capsys.readouterr().out


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------


def test_run_publishes_with_the_gates_exit_code_and_refuses_an_existing_output(tmp_path, capsys):
    engine = build_engine_dir(tmp_path / "engine", filters=("R", "G", "B"), cube=False, n_stars=40)
    ranges = tmp_path / "ranges.json"
    ranges.write_text(json.dumps({"sky_level": {"high": 0.05, "unit": "display"}}))
    argv = ["run", str(engine), "--output", str(tmp_path / "out")]

    assert cli.main([*argv, "--ranges", str(ranges)]) == cli.EXIT_VETOED
    line = last_line(capsys)
    assert line.startswith("run published out (sha256:") and line.endswith("(sky_level)")
    assert (tmp_path / "out" / "candidate.tif").is_file()  # published with its veto on record

    assert cli.main(argv) == cli.EXIT_USAGE
    assert (
        last_line(capsys) == "run refused: out exists: outputs are create-only, choose a new folder"
    )


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------


def test_verify_says_whether_a_folder_is_as_its_receipt_records(tmp_path, capsys):
    from astro_rsi.receipt import file_entry, write_receipt

    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "candidate.tif").write_bytes(b"pixels")
    written = write_receipt(
        folder / "receipt.json", {"outputs": [file_entry(folder / "candidate.tif")]}
    )

    assert cli.main(["verify", str(folder)]) == cli.EXIT_OK
    expected = f"verify OK: out is as its receipt records ({written['receiptId'][:19]}, 1 file(s))"
    assert last_line(capsys) == expected

    (folder / "candidate.tif").write_bytes(b"pixelz")
    assert cli.main(["verify", str(folder)]) == cli.EXIT_FAILED
    line = "verify FAILED: candidate.tif: size or SHA-256 differs from the receipt"
    assert last_line(capsys) == line
