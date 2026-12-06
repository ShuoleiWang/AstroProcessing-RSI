"""Measuring the masters: sky, noise, stars, saturation, sampling and the channel set."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from synth_masters import build_engine_dir, star_field, wcs_header

from astro_rsi.conditions import _channel_set_name, measure_channel, measure_conditions
from astro_rsi.contracts import Channel, Handoff
from astro_rsi.handoff import channel_role, read_handoff

SHAPE = (512, 768)


def _channel(tmp_path: Path, data: np.ndarray, name: str = "L") -> Channel:
    path = tmp_path / f"{name}.fits"
    fits.writeto(path, data, wcs_header(data.shape, sip=False))
    return Channel(
        name=name,
        role=channel_role(name),
        path=path,
        shape=data.shape,
        integration_seconds=3600.0,
        frame_count=12,
        pixel_scale_arcsec=1.0,
        wcs_signs="-+++",
        has_sip=False,
    )


@pytest.mark.parametrize(
    "kind,fwhm,beta",
    [("gaussian", 2.5, 3.0), ("gaussian", 5.0, 3.0), ("moffat", 3.0, 2.5), ("moffat", 4.5, 4.0)],
)
def test_fwhm_sky_and_noise_are_measured_within_tolerance(tmp_path, kind, fwhm, beta):
    data = star_field(SHAPE, fwhm=fwhm, kind=kind, beta=beta, sky=300.0, noise=5.0)
    cc = measure_channel(_channel(tmp_path, data))
    assert cc.fwhm_px == pytest.approx(fwhm, rel=0.03)
    assert cc.fwhm_arcsec == pytest.approx(cc.fwhm_px * 1.0)
    # Faint star wings below the clip lift the sky slightly in this dense field: within 0.1 sigma.
    assert cc.sky_level_adu == pytest.approx(300.0, abs=0.5)
    assert cc.sky_noise_adu == pytest.approx(5.0, rel=0.05)
    assert cc.star_count >= 20 and cc.ellipticity < 0.05
    assert cc.saturation_adu is None and cc.saturated_fraction == 0.0


def test_ellipticity_is_measured(tmp_path):
    data = star_field(SHAPE, fwhm=4.0, ellipticity=0.2, sky=300.0, noise=5.0)
    cc = measure_channel(_channel(tmp_path, data))
    assert cc.ellipticity == pytest.approx(0.2, abs=0.03)
    assert cc.fwhm_px == pytest.approx(4.0, rel=0.03)


def test_sky_robust_to_a_large_object(tmp_path):
    data = star_field(SHAPE, fwhm=3.0, sky=300.0, noise=5.0, blob=200.0)
    # Built to fail: the frame median is pulled far above the sky by the object.
    assert np.median(data) > 330.0
    cc = measure_channel(_channel(tmp_path, data))
    assert cc.sky_level_adu == pytest.approx(300.0, rel=0.01)
    assert cc.sky_noise_adu == pytest.approx(5.0, rel=0.05)


def test_fewer_than_20_stars_gives_no_fwhm(tmp_path):
    few = measure_channel(_channel(tmp_path, star_field(SHAPE, n_stars=15), "L"))
    assert few.fwhm_px is None and few.fwhm_arcsec is None and few.ellipticity is None
    assert few.star_count < 20
    enough = measure_channel(_channel(tmp_path, star_field(SHAPE, n_stars=40), "R"))
    assert enough.fwhm_px is not None


@pytest.mark.parametrize("blob", [0.0, 1000.0, 3000.0])
def test_saturation_is_found_and_a_flat_nebula_is_not_taken_for_it(tmp_path, blob):
    # ``blob``: a bright extended nebula whose broad top is flat within a star stamp; it is not a
    # saturated star core, so it must not set the saturation level, the saturated share or the
    # ceiling that keeps bright stars out of the FWHM fits.
    data = star_field(SHAPE, fwhm=4.0, sky=300.0, noise=5.0, saturate=20000.0, blob=blob)
    cc = measure_channel(_channel(tmp_path, data))
    assert cc.saturation_adu == pytest.approx(20000.0, rel=0.01)
    assert 0 < cc.saturated_fraction < 0.001
    assert cc.fwhm_px == pytest.approx(4.0, rel=0.03)  # flat cores stay out of the FWHM
    unsaturated = star_field(SHAPE, fwhm=4.0, sky=300.0, noise=5.0, blob=blob)
    assert cc.star_count >= 0.9 * measure_channel(_channel(tmp_path, unsaturated, "R")).star_count


def test_lrgb_conditions_name_the_set_and_compare_star_snr(tmp_path):
    root = build_engine_dir(tmp_path / "e", superl=True, fwhm=3.0)
    c = measure_conditions(read_handoff(root))
    assert c.channel_set == "LRGB"
    assert c.pixel_scale_arcsec == pytest.approx(1.0)
    assert c.field_deg == pytest.approx((768 / 3600, 512 / 3600))
    assert c.sampling == "critical"
    assert c.integration_hours == pytest.approx(
        {"L": 20 / 12, "R": 21 / 12, "G": 22 / 12, "B": 23 / 12}
    )
    assert [cc.name for cc in c.channels] == ["B", "G", "L", "R", "SuperL"]
    assert any("Finest resolvable scale" in n for n in c.notes)
    assert any("R: a typical star's S/N" in n for n in c.notes)
    assert not any("integration-time" in n for n in c.notes)


def _handoff(names):
    channels = tuple(
        Channel(
            name=n,
            role=channel_role(n),
            path=Path(f"{n}.fits"),
            shape=(10, 10),
            integration_seconds=None,
            frame_count=None,
            pixel_scale_arcsec=1.0,
            wcs_signs="-+++",
            has_sip=False,
        )
        for n in names
    )
    return Handoff(
        root=Path("."),
        receipt_id=None,
        target=None,
        channels=channels,
        color_cube=None,
        is_mosaic=False,
        same_grid=True,
    )


@pytest.mark.parametrize(
    "names,expected",
    [
        (["L"], "L"),
        (["R", "G", "B"], "RGB"),
        (["L", "R", "G", "B"], "LRGB"),
        (["L", "R", "G", "B", "SuperL"], "LRGB"),
        (["Ha", "R", "G", "B"], "HaRGB"),
        (["H-alpha", "L", "Red", "Green", "Blue"], "HaLRGB"),
        (["SII", "Ha", "OIII"], "SHO"),
        (["Ha", "OIII"], "HOO"),
        (["Ha", "O3"], "HOO"),
        (["SuperL"], "SuperL"),
        (["L", "Ha"], "Ha+L"),
        (["R", "G"], "G+R"),
        (["L", "R", "G", "B", "Clear"], "B+Clear+G+L+R"),
        (["SII", "Ha", "OIII", "R", "G", "B"], "SHO+RGB"),
        (["OIII", "R", "SII", "G", "Ha", "B"], "SHO+RGB"),
        (["Ha", "OIII", "SII", "SuperL", "L", "R", "G", "B"], "SHO+LRGB"),
        (["O3", "Ha", "R", "G", "B"], "HOO+RGB"),
        (["Ha", "OIII", "SII", "L"], "Ha+L+OIII+SII"),
    ],
)
def test_channel_sets_get_their_canonical_names(names, expected):
    assert _channel_set_name(_handoff(names)) == expected


@pytest.mark.parametrize("fill", [np.nan, 0.0])
def test_no_data_regions_are_excluded_from_the_sky(tmp_path, fill):
    # A mosaic canvas with a third of the frame outside coverage, as NaN or as exact zeros:
    # the sky and noise are those of the covered area, and nothing divides by a zero spread.
    data = star_field(SHAPE, fwhm=3.0, sky=300.0, noise=5.0)
    data[:, :256] = fill
    cc = measure_channel(_channel(tmp_path, data))
    assert cc.sky_level_adu == pytest.approx(300.0, abs=1.0)
    assert cc.sky_noise_adu == pytest.approx(5.0, rel=0.1)


def test_a_master_without_varying_sky_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="sky noise is zero|no tile"):
        measure_channel(_channel(tmp_path, np.full(SHAPE, 300.0, np.float32)))
