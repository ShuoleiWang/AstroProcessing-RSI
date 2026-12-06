"""Reading an engine output folder and a folder of loose masters."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from synth_masters import build_engine_dir

from astro_rsi.handoff import (
    LOOSE_PROVENANCE,
    channel_role,
    mosaic_depth,
    read_handoff,
    read_loose_masters,
)


@pytest.mark.parametrize(
    "name,role",
    [
        ("L", "luminance"),
        ("Lum", "luminance"),
        ("Luminance", "luminance"),
        ("R", "red"),
        ("Red", "red"),
        ("G", "green"),
        ("Green", "green"),
        ("B", "blue"),
        ("Blue", "blue"),
        ("Ha", "narrowband"),
        ("H-alpha", "narrowband"),
        ("Halpha", "narrowband"),
        ("SII", "narrowband"),
        ("S2", "narrowband"),
        ("OIII", "narrowband"),
        ("O3", "narrowband"),
        ("NII", "narrowband"),
        ("SuperL", "super_luminance"),
        ("UV-IR", "other"),
        ("Clear", "other"),
    ],
)
def test_filter_tokens_get_their_roles(name, role):
    assert channel_role(name) == role


def test_an_lrgb_output_is_read_with_its_roles_wcs_and_coverage(tmp_path):
    root = build_engine_dir(tmp_path / "out", superl=True, n_stars=10)
    h = read_handoff(root)
    assert h.receipt_id == "sha256:synthetic"
    assert h.target == "Example Field"  # from the QC manifest; masters carry no OBJECT
    assert [c.name for c in h.channels] == ["B", "G", "L", "R", "SuperL"]
    L = h.channel("L")
    assert L.role == "luminance" and L.shape == (512, 768)
    assert L.integration_seconds == 300.0 * 20 and L.frame_count == 20
    assert L.pixel_scale_arcsec == pytest.approx(1.0, rel=1e-9)
    assert L.wcs_signs == "-+++" and L.has_sip
    assert h.channel("SuperL").role == "super_luminance"
    assert h.color_cube == root / "LRGB.fits"
    assert not h.is_mosaic and h.same_grid
    assert set(h.coverage) == {"L", "R", "G", "B"}
    assert h.coverage["L"].name == "L_coverageFraction.fits"


@pytest.mark.parametrize("sip", [False, True])
def test_mosaic_depth_from_panel_maps(tmp_path, sip):
    # Panels over columns 0-499 (10 frames) and 300-767 (6 frames): per-pixel frames are 10 on 300
    # columns, 16 on 200 and 6 on 268; the median over covered pixels is 10 frames (3000 s).
    root = build_engine_dir(
        tmp_path / "d",
        filters=("R", "G", "B"),
        mosaic=True,
        sip=sip,
        n_stars=10,
        panels=((0, 500, 10), (300, 768, 6)),
    )
    h = read_handoff(root)
    for c in h.channels:
        assert c.frame_count == 10 and c.integration_seconds == pytest.approx(3000.0)
    depth = mosaic_depth(root, root / "R.fits", "R")
    assert (
        depth is not None and depth.panels == 2 and depth.frames_p5 == 6 and depth.frames_p95 == 16
    )
    # One panel's map missing: no depth at all rather than a partial sum.
    (root / "details" / "runs" / "P2" / "coverage" / "G_acceptedSampleCount.fits").unlink()
    assert mosaic_depth(root, root / "G.fits", "G") is None
    assert read_handoff(root).channel("G").integration_seconds is None


@pytest.mark.parametrize(
    "receipt", [{"success": False, "state": "SOLVED"}, {"state": "UNSOLVED_WORKING"}]
)
def test_unpublished_receipt_is_refused(tmp_path, receipt):
    root = build_engine_dir(tmp_path / "u", filters=("L",), n_stars=5)
    (root / "receipt.json").write_text(json.dumps({"receiptId": "x", **receipt}))
    with pytest.raises(ValueError, match="did not publish verified masters"):
        read_handoff(root)


def test_loose_masters_are_read_by_filter_or_by_given_tokens(tmp_path):
    root = build_engine_dir(
        tmp_path / "loose", filters=("R", "G", "B"), receipt=False, n_stars=5, cube=False
    )
    h = read_loose_masters(root)
    assert h.receipt_id is None and h.color_cube is None and not h.coverage
    assert [c.name for c in h.channels] == ["B", "G", "R"] and h.same_grid
    assert {c.role for c in h.channels} == {"red", "green", "blue"}
    assert "provenance unknown" in LOOSE_PROVENANCE
    # Explicit names: only those files, under those tokens (a header FILTER "O" becomes OIII).
    named = read_loose_masters(root, {"R.fits": "OIII", "G.fits": "Ha"})
    assert [(c.name, c.role) for c in named.channels] == [
        ("OIII", "narrowband"),
        ("Ha", "narrowband"),
    ]
    with pytest.raises(ValueError, match="no such file"):
        read_loose_masters(root, {"X.fits": "R"})
    with pytest.raises(ValueError, match="more than one file"):
        read_loose_masters(root, {"R.fits": "R", "G.fits": "R"})
    with fits.open(root / "B.fits", mode="update", memmap=False) as hdul:
        del hdul[0].header["FILTER"]
    with pytest.raises(ValueError, match="no FILTER keyword"):
        read_loose_masters(root)


def test_same_grid_detects_wcs_and_shape_differences(tmp_path):
    root = build_engine_dir(tmp_path / "g", filters=("L", "R"), n_stars=5, cube=False)
    assert read_handoff(root).same_grid

    def rewrite(key, value):
        with fits.open(root / "R.fits", mode="update", memmap=False) as hdul:
            hdul[0].header[key] = value

    crval = fits.getheader(root / "R.fits")["CRVAL1"]
    rewrite("CRVAL1", crval * (1 + 1e-12))  # below tolerance
    assert read_handoff(root).same_grid
    rewrite("CRVAL1", crval + 1e-6)  # 3.6 mas: a different grid
    assert not read_handoff(root).same_grid

    root2 = build_engine_dir(
        tmp_path / "g2", filters=("L", "R"), n_stars=5, cube=False, shapes={"R": (500, 768)}
    )
    assert not read_handoff(root2).same_grid


def test_what_is_not_an_engine_output_is_refused(tmp_path):
    with pytest.raises(ValueError, match="not a directory"):
        read_handoff(tmp_path / "missing")
    no_receipt = build_engine_dir(tmp_path / "nr", filters=("L",), receipt=False, n_stars=5)
    with pytest.raises(ValueError, match="no receipt.json"):
        read_handoff(no_receipt)
    no_masters = tmp_path / "nm"
    no_masters.mkdir()
    (no_masters / "receipt.json").write_text(json.dumps({"receiptId": "x"}))
    with pytest.raises(ValueError, match="no mono master"):
        read_handoff(no_masters)
    bad = build_engine_dir(tmp_path / "bad", filters=("L",), n_stars=5)
    (bad / "receipt.json").write_text("{not json")
    with pytest.raises(ValueError, match="unreadable"):
        read_handoff(bad)


@pytest.mark.parametrize("cut", ["header", "data"])
def test_an_unreadable_or_truncated_master_fails_closed(tmp_path, cut):
    # Skipping it would silently turn an LRGB set into RGB.
    root = build_engine_dir(tmp_path / "t", n_stars=5)
    raw = (root / "L.fits").read_bytes()
    (root / "L.fits").write_bytes(raw[:1000] if cut == "header" else raw[: len(raw) // 2])
    with pytest.raises(ValueError, match="L.fits: (unreadable|truncated)"):
        read_handoff(root)


def _record_hashes(root: Path) -> None:
    arts = [
        {"relativePath": p.name, "sha256": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in sorted(root.glob("*.fits"))
    ]
    (root / "receipt.json").write_text(
        json.dumps({"receiptId": "x", "finalProducts": {"artifacts": arts}})
    )


def test_masters_are_checked_against_the_receipts_hashes(tmp_path):
    root = build_engine_dir(tmp_path / "h", filters=("R", "G", "B"), n_stars=5)
    assert read_handoff(root).masters_verified is None  # the receipt records no hashes
    _record_hashes(root)
    assert read_handoff(root).masters_verified is True
    with fits.open(root / "G.fits", mode="update", memmap=False) as hdul:
        hdul[0].data[10, 10] += 1.0
    with pytest.raises(ValueError, match="G.fits: SHA-256 differs"):
        read_handoff(root)
    _record_hashes(root)
    fits.writeto(root / "Extra.fits", np.zeros((4, 4), np.float32))
    with pytest.raises(ValueError, match="Extra.fits: the engine's receipt records hashes but not"):
        read_handoff(root)
