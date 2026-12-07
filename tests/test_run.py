"""The run: what it publishes, what it refuses, and what a failure leaves behind."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import tifffile
from synth_masters import build_engine_dir

from astro_rsi import __version__
from astro_rsi import run as run_module
from astro_rsi.gates import UNIVERSAL_RANGES
from astro_rsi.handoff import read_handoff
from astro_rsi.receipt import file_entry, receipt_id
from astro_rsi.run import STAGING_SUFFIX, RunRefused, RunResult, run


def quiet(line: str) -> None:
    """The run's progress lines are not what these tests are about."""


@pytest.fixture(scope="module")
def masters(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_engine_dir(
        tmp_path_factory.mktemp("lrgb") / "engine",
        filters=("L", "R", "G", "B"),
        cube=False,
        n_stars=40,
    )


@pytest.fixture(scope="module")
def published(masters: Path, tmp_path_factory: pytest.TempPathFactory) -> RunResult:
    output = tmp_path_factory.mktemp("published") / "out"
    return run(read_handoff(masters), output, UNIVERSAL_RANGES, log=quiet)


def staging_of(output: Path) -> Path:
    return output.with_name(output.name + STAGING_SUFFIX)


def test_a_run_publishes_a_candidate_its_gate_values_and_a_receipt(masters, published):
    output = published.output
    assert sorted(p.name for p in output.iterdir()) == [
        "candidate.tif",
        "receipt.json",
        "review.md",
    ]
    assert not staging_of(output).exists()

    receipt = json.loads((output / "receipt.json").read_text())
    assert receipt["receiptId"] == receipt_id(receipt) == published.receipt_id
    assert receipt["tool"] == {"name": "astro-rsi", "version": __version__}
    assert receipt["outputs"] == [file_entry(output / n) for n in ("candidate.tif", "review.md")]
    files = {f["channel"]: f for f in receipt["masters"]["files"]}
    assert files["R"] == {"channel": "R", **file_entry(masters / "R.fits")}
    assert receipt["candidate"]["channels"] == ["R", "G", "B"]
    assert receipt["candidate"]["not_used"] == ["L"]

    picture = tifffile.imread(output / "candidate.tif")
    assert picture.dtype == np.uint16 and picture.shape == (512, 768, 3)
    assert np.median(picture) / 65535 == pytest.approx(0.10, abs=0.005)  # the sky's display level
    gates = {g.gate: g for g in published.gates}
    assert gates["sky_level"].value == pytest.approx(0.10, abs=0.005)
    assert [g["gate"] for g in receipt["gates"]] == [g.gate for g in published.gates]

    review = (output / "review.md").read_text()
    assert "a starting point, not a finished picture" in review
    assert "| sky_level | NO_RANGE |" in review


def test_a_second_run_has_the_same_receipt_id_and_cannot_replace_the_first(
    masters, published, tmp_path
):
    again = run(read_handoff(masters), tmp_path / "again", UNIVERSAL_RANGES, log=quiet)
    assert again.receipt_id == published.receipt_id

    before = file_entry(published.output / "receipt.json")
    with pytest.raises(RunRefused, match="outputs are create-only"):
        run(read_handoff(masters), published.output, UNIVERSAL_RANGES, log=quiet)
    assert file_entry(published.output / "receipt.json") == before


def test_pixels_without_data_are_written_at_the_floor_and_left_out_of_the_gates(tmp_path):
    engine = build_engine_dir(
        tmp_path / "engine", filters=("R", "G", "B"), cube=False, n_stars=40, nan_border=40
    )
    result = run(read_handoff(engine), tmp_path / "out", UNIVERSAL_RANGES, log=quiet)

    valid = np.load(result.output / "valid.npy")
    picture = tifffile.imread(result.output / "candidate.tif")
    assert not valid[:40].any() and valid[40:, 40:].all()
    assert (picture[~valid] == 1).all()
    receipt = json.loads((result.output / "receipt.json").read_text())
    assert receipt["candidate"]["no_data_pixels"] == int((~valid).sum())
    verdicts = {g.gate: g.verdict for g in result.gates}
    assert verdicts["black_clip"] == "NO_VETO"  # the border is not a crushed shadow


def test_a_run_that_is_refused_or_fails_leaves_nothing(masters, tmp_path, monkeypatch):
    narrowband = build_engine_dir(
        tmp_path / "sho", filters=("SII", "Ha", "OIII"), cube=False, n_stars=40
    )
    with pytest.raises(RunRefused, match="no candidate is formed from the channels"):
        run(read_handoff(narrowband), tmp_path / "refused", UNIVERSAL_RANGES, log=quiet)

    def broken(*args, **kwargs):
        raise RuntimeError("the gates broke")

    monkeypatch.setattr(run_module, "run_gates", broken)
    with pytest.raises(RuntimeError, match="the gates broke"):
        run(read_handoff(masters), tmp_path / "failed", UNIVERSAL_RANGES, log=quiet)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["sho"]
