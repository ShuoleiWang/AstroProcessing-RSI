"""Loading a display picture (TIFF, PNG, JPEG, masks) and judging a value against a range."""

import math

import numpy as np
import pytest
import tifffile
from synth_display import image, sky

from astro_rsi.contracts import Range
from astro_rsi.gates import (
    DisplayImage,
    load_display,
    registered,
    result_ids,
    run_gates,
)
from astro_rsi.gates.base import Measure, judge


def test_mono_is_promoted_and_values_checked():
    a = np.full((8, 9), 0.25, np.float32)
    im = DisplayImage(a, 1.0)
    assert im.rgb.shape == (8, 9, 3) and np.all(im.rgb == 0.25)
    assert np.allclose(im.luminance, 0.25)
    with pytest.raises(ValueError):
        DisplayImage(np.full((4, 4, 3), 1.5, np.float32), 1.0)
    with pytest.raises(ValueError):
        DisplayImage(np.zeros((4, 4, 2), np.float32), 1.0)
    with pytest.raises(ValueError):
        DisplayImage(np.zeros((4, 4, 3), np.float32), 0.0)


def test_every_gate_registered_in_priority_order():
    assert registered() == (
        "sky_level",
        "black_clip",
        "white_clip",
        "empty_frame",
        "sky_neutrality",
        "sky_mottle",
        "star_saturation",
        "green_stars",
        "texture",
    )
    assert "sky_mottle:0.65-1.3" in result_ids()
    assert len(result_ids()) == len(set(result_ids()))


def test_load_display_big_endian_and_8_bit_tiff(tmp_path):
    rng = np.random.default_rng(4)
    a = rng.integers(0, 65536, (40, 30, 3), dtype=np.uint16)
    p = tmp_path / "be.tif"
    tifffile.imwrite(p, a, photometric="rgb", byteorder=">")
    im = load_display(p, 0.65)
    assert np.allclose(im.rgb, a / 65535.0, atol=1e-6) and im.quantum == pytest.approx(1 / 65535)
    p8 = tmp_path / "b.tif"
    tifffile.imwrite(p8, (a >> 8).astype(np.uint8), photometric="rgb")
    im8 = load_display(p8, 0.65, block=2)
    assert im8.quantum == pytest.approx(1 / 255 / 4)


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_load_display_png(tmp_path, dtype):
    import imagecodecs

    top = np.iinfo(dtype).max
    rng = np.random.default_rng(4)
    a = rng.integers(0, top + 1, (40, 24, 3), dtype=dtype)
    p = tmp_path / "x.png"
    p.write_bytes(imagecodecs.png_encode(a))
    im = load_display(p, 1.0)
    assert np.allclose(im.rgb, a / top, atol=1e-6)
    blocked = load_display(p, 1.0, block=2, window=(4, 0, 40, 24))
    ref = a[4:40].astype(np.float64).reshape(18, 2, 12, 2, 3).mean(axis=(1, 3)) / top
    assert np.allclose(blocked.rgb, ref, atol=1e-6)


def test_load_display_jpeg(tmp_path):
    import imagecodecs

    a = np.zeros((32, 48, 3), np.uint8)
    a[:, :24] = (200, 100, 50)  # two flat halves: JPEG keeps flat 8x8 blocks almost exactly
    a[:, 24:] = (20, 40, 60)
    p = tmp_path / "x.JPG"
    p.write_bytes(imagecodecs.jpeg8_encode(a, level=95))
    im = load_display(p, 1.0)
    assert im.shape == (32, 48)
    assert np.allclose(im.rgb[4:28, 4:20], np.array([200, 100, 50]) / 255, atol=0.03)
    assert np.allclose(im.rgb[4:28, 28:44], np.array([20, 40, 60]) / 255, atol=0.03)
    with pytest.raises(ValueError, match="TIFF, PNG and JPEG"):
        load_display(tmp_path / "x.bmp", 1.0)


def test_judge_never_passes_without_samples_or_a_number_and_reports_a_missing_range():
    ranges = {"g": Range(0.0, 1.0)}
    assert judge(Measure("g", 0.5, 10, 10, "d"), ranges).verdict == "NO_VETO"
    assert judge(Measure("g", 1.5, 10, 10, "d"), ranges).verdict == "VETO"
    assert judge(Measure("g", 0.5, 9, 10, "d"), ranges).verdict == "NOT_MEASURED"
    assert judge(Measure("g", math.nan, 10, 10, "d"), ranges).verdict == "NOT_MEASURED"
    assert judge(Measure("g", None, 10, 10, "d"), ranges).verdict == "NOT_MEASURED"
    r = judge(Measure("h", 0.5, 10, 10, "d"), ranges)
    assert r.verdict == "NO_RANGE" and r.allowed is None and r.value == 0.5 and r.detail == "d"
    unmeasured = judge(Measure("h", None, 0, 1, "why", note="why"), ranges)
    assert unmeasured.verdict == "NOT_MEASURED" and unmeasured.detail == "why"


def test_nonfinite_image_is_never_measured():
    a = sky(300, 300)
    a[5, 5, 1] = np.nan
    res = run_gates(image(a), {"sky_level": Range(0, 1), "black_clip": Range(None, 0.0)})
    assert res and all(r.verdict == "NOT_MEASURED" for r in res)


def test_valid_mask_through_loading(tmp_path):
    a = np.full((40, 60, 3), 30000, np.uint16)
    p = tmp_path / "v.tif"
    tifffile.imwrite(p, a, photometric="rgb")
    valid = np.ones((40, 60), bool)
    valid[0:3, 0:5] = False
    im = load_display(p, 1.0, block=4, window=(0, 0, 40, 60), valid=valid)
    assert (
        im.valid.shape == (10, 15)
        and not im.valid[0, 0]
        and not im.valid[0, 1]
        and im.valid[1, 0]
        and im.valid.sum() == 148
    )
    with pytest.raises(ValueError):
        load_display(p, 1.0, valid=np.ones((10, 10), bool))
    with pytest.raises(ValueError):
        DisplayImage(np.zeros((4, 4, 3), np.float32), 1.0, valid=np.ones((3, 4), bool))
