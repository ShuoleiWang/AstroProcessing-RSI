"""The unit map, the WCS written for PixInsight, and create-only FITS and TIFF writing."""

from __future__ import annotations

import numpy as np
import pytest
import tifffile
from astropy.io import fits
from astropy.wcs import WCS
from synth_masters import wcs_header

from astro_rsi.pixels import (
    UnitMap,
    _separation_arcsec,
    fit_unit_map,
    read_unit_fits,
    tan_header_for_pixinsight,
    to_adu,
    to_unit,
    wcs_check_points,
    write_adu_fits,
    write_tiff16,
    write_unit_fits,
)

SHAPE = (512, 768)


# --------------------------------------------------------------------------
# Unit map
# --------------------------------------------------------------------------


def test_unit_map_bounds_and_zero_lo():
    a = np.array([[1.0, 5.0], [np.nan, 80000.0]], dtype=np.float32)
    b = np.array([[0.0, 3.0]], dtype=np.float32)
    m = fit_unit_map([a, b])
    assert m == UnitMap(lo=0.0, hi=80000.0)
    neg = fit_unit_map([a, np.array([-12.5], dtype=np.float32)])
    assert neg.lo == -12.5 and neg.hi == 80000.0
    with pytest.raises(ValueError):
        fit_unit_map([np.array([np.nan, np.inf])])


def test_round_trip_error_bound():
    rng = np.random.default_rng(1)
    adu = np.concatenate([rng.uniform(-50, 300, 200000), rng.uniform(300, 90000, 200000)]).astype(
        np.float32
    )
    m = fit_unit_map([adu])
    unit, mask = to_unit(adu, m)
    assert unit.dtype == np.float32 and unit.min() >= 0 and unit.max() <= 1 and not mask.any()
    back = to_adu(unit, m)
    err = np.abs(back.astype(np.float64) - adu)
    bound = 2.0**-24 * ((m.hi - m.lo) + np.abs(adu.astype(np.float64)))
    assert np.all(err <= bound)
    # Built to fail: a float16 unit image breaks the stated bound.
    coarse = to_adu(unit.astype(np.float16).astype(np.float32), m)
    assert np.any(np.abs(coarse.astype(np.float64) - adu) > bound)


def test_nan_handling():
    adu = np.array([[10.0, np.nan], [np.inf, 50.0]], dtype=np.float32)
    m = fit_unit_map([adu])
    unit, mask = to_unit(adu, m)
    assert mask.tolist() == [[False, True], [True, False]]
    assert unit[0, 1] == 0.0 and unit[1, 0] == 0.0
    back = to_adu(unit, m, mask)
    assert np.isnan(back[0, 1]) and np.isnan(back[1, 0]) and back[0, 0] == pytest.approx(10.0)
    assert not np.isnan(to_adu(unit, m)).any()


def test_to_unit_refuses_pixels_outside_the_map():
    with pytest.raises(ValueError, match="outside the unit map"):
        to_unit(np.array([5.0, 200.0]), UnitMap(0.0, 100.0))


# --------------------------------------------------------------------------
# WCS for PixInsight
# --------------------------------------------------------------------------


def _pi_reads(path, px, py):
    """PixInsight 1.9.5 as measured: TAN only, mirrored top to bottom when CD1_2 <= 0,
    image (px, py) = 0-based pixel (px - 0.5, py - 0.5)."""
    h = fits.getheader(path)
    rows = h["NAXIS2"]
    tan = fits.Header()
    for k in ("CRVAL1", "CRVAL2", "CRPIX1", "CRPIX2", "CD1_1", "CD1_2", "CD2_1", "CD2_2"):
        tan[k] = h[k]
    tan["CTYPE1"], tan["CTYPE2"] = "RA---TAN", "DEC--TAN"
    w = WCS(tan)
    row = py - 0.5
    if not h["CD1_2"] > 0:
        row = rows - 1 - row
    return w.all_pix2world(px - 0.5, row, 0)


@pytest.mark.parametrize("sip", [True, False])
@pytest.mark.parametrize("theta,parity", [(30, 1), (-30, 1), (30, -1), (-30, -1)])
def test_flip_and_check_points_all_sign_patterns(tmp_path, theta, parity, sip):
    header = wcs_header(SHAPE, theta_deg=theta, parity=parity, sip=sip)
    tan = tan_header_for_pixinsight(header, SHAPE)
    assert tan.flip_rows == (header["CD1_2"] <= 0)
    assert tan.header["CD1_2"] > 0
    assert tan.header["CTYPE1"] == "RA---TAN" and "A_ORDER" not in tan.header

    image = np.tile(np.linspace(0, 1, SHAPE[0], dtype=np.float32)[:, None], (1, SHAPE[1]))
    path = write_unit_fits(tmp_path / "u.fits", image, tan)
    stored = fits.getdata(path, memmap=False)
    assert (stored[0, 0] == 1.0) == tan.flip_rows  # rows reversed only when needed
    assert np.array_equal(read_unit_fits(path, tan.flip_rows), image)

    points = wcs_check_points(tan, SHAPE)
    assert len(points) == 5
    assert (points[0]["x"], points[0]["y"]) == (384.0, 256.0)
    for p in points:
        ra, dec = _pi_reads(path, p["x"], p["y"])
        assert (
            _separation_arcsec(ra, dec, p["ra_deg"], p["dec_deg"]) <= tan.max_residual_arcsec + 1e-6
        )

    # Against the TAN header as written, PixInsight's reading must agree to far below 0.1 arcsec,
    # and a half-pixel convention error (0.7 arcsec at 1 arcsec/px) must exceed that tolerance.
    for p in wcs_check_points(tan, SHAPE, written=True):
        assert (
            _separation_arcsec(*_pi_reads(path, p["x"], p["y"]), p["ra_deg"], p["dec_deg"]) < 1e-3
        )
        assert (
            _separation_arcsec(
                *_pi_reads(path, p["x"] + 0.5, p["y"] + 0.5), p["ra_deg"], p["dec_deg"]
            )
            > 0.1
        )

    if not sip:
        # Built to fail: with the half-pixel convention dropped, the check fails at every point.
        off = [
            _separation_arcsec(
                *_pi_reads(path, p["x"] + 0.5, p["y"] + 0.5), p["ra_deg"], p["dec_deg"]
            )
            for p in points
        ]
        assert min(off) > 0.6


def test_tan_fit_beats_dropping_sip_and_is_exact_without_sip():
    header = wcs_header(SHAPE, sip=True)
    tan = tan_header_for_pixinsight(header, SHAPE)
    full = WCS(header)
    plain = header.copy()
    for k in list(plain):
        if k.startswith(("A_", "B_")):
            del plain[k]
    plain["CTYPE1"], plain["CTYPE2"] = "RA---TAN", "DEC--TAN"
    yy, xx = np.meshgrid(
        np.linspace(0, SHAPE[0] - 1, 9), np.linspace(0, SHAPE[1] - 1, 9), indexing="ij"
    )
    ra, dec = full.all_pix2world(xx.ravel(), yy.ravel(), 0)
    dropped = np.max(
        _separation_arcsec(ra, dec, *WCS(plain).all_pix2world(xx.ravel(), yy.ravel(), 0))
    )
    assert dropped > 1.0
    assert tan.max_residual_arcsec < 0.7 * dropped

    exact = tan_header_for_pixinsight(wcs_header(SHAPE, sip=False), SHAPE)
    assert exact.max_residual_arcsec < 1e-4


# --------------------------------------------------------------------------
# Create-only I/O
# --------------------------------------------------------------------------


def _no_leftovers(directory):
    return not any(p.name.endswith(".part") for p in directory.iterdir())


def test_create_only_refusal(tmp_path):
    unit = np.full((8, 8), 0.5, dtype=np.float32)
    path = write_unit_fits(tmp_path / "a.fits", unit, None)
    with pytest.raises(FileExistsError):
        write_unit_fits(path, np.zeros((8, 8), dtype=np.float32), None)
    assert np.all(fits.getdata(path, memmap=False) == 0.5)  # untouched
    with pytest.raises(FileExistsError):
        write_tiff16(path, np.zeros((8, 8)))
    with pytest.raises(FileExistsError):
        write_adu_fits(path, np.zeros((8, 8), dtype=np.float32), fits.getheader(path))
    assert _no_leftovers(tmp_path)


def test_write_tiff16(tmp_path):
    rng = np.random.default_rng(2)
    rgb = rng.uniform(0, 1, (20, 30, 3))
    rgb[0, 0] = [0.0, 1.0, 0.5]
    path = write_tiff16(tmp_path / "rgb.tif", rgb)
    back = tifffile.imread(path)
    assert back.dtype == np.uint16 and back.shape == (20, 30, 3)
    assert np.array_equal(back, np.rint(rgb * 65535).astype(np.uint16))
    mono = write_tiff16(tmp_path / "mono.tif", rgb[..., 0])
    assert tifffile.imread(mono).shape == (20, 30)
    with pytest.raises(ValueError):
        write_tiff16(tmp_path / "bad.tif", rgb * 1.01 + 0.01)
    with pytest.raises(ValueError):
        write_tiff16(tmp_path / "nan.tif", np.full((4, 4), np.nan))
    assert _no_leftovers(tmp_path)
