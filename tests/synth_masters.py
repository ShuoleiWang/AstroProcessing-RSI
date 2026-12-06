"""Synthetic engine output folders with known stars, sky, noise and WCS, built in the test."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.time import Time

GAUSS_FWHM = 2.0 * math.sqrt(2.0 * math.log(2.0))


def wcs_header(
    shape: tuple[int, int],
    *,
    theta_deg: float = 30.0,
    parity: int = 1,
    scale_arcsec: float = 1.0,
    sip: bool = True,
) -> fits.Header:
    """A TAN header, with SIP distortion when ``sip``; ``theta_deg`` sets the sign of CD1_2
    (sin theta), ``parity`` the handedness."""
    rows, cols = shape
    s, t = scale_arcsec / 3600.0, math.radians(theta_deg)
    cd = s * np.array([[-math.cos(t) * parity, math.sin(t)], [math.sin(t) * parity, math.cos(t)]])
    h = fits.Header()
    h["WCSAXES"] = 2
    h["CTYPE1"], h["CTYPE2"] = ("RA---TAN-SIP", "DEC--TAN-SIP") if sip else ("RA---TAN", "DEC--TAN")
    h["CUNIT1"], h["CUNIT2"] = "deg", "deg"
    h["CRVAL1"], h["CRVAL2"] = 120.0, -20.0  # an arbitrary field
    h["CRPIX1"], h["CRPIX2"] = cols / 2 + 0.5, rows / 2 + 0.5
    h["CD1_1"], h["CD1_2"], h["CD2_1"], h["CD2_2"] = cd[0, 0], cd[0, 1], cd[1, 0], cd[1, 1]
    h["RADESYS"] = "ICRS"
    if sip:
        # About 2 px of distortion at the corners of a 512 x 768 frame.
        h["A_ORDER"], h["B_ORDER"] = 3, 3
        h["A_2_0"], h["A_0_2"], h["A_1_1"] = 1.2e-5, -6e-6, 3e-6
        h["B_2_0"], h["B_0_2"], h["B_1_1"] = -3e-6, 9e-6, 6e-6
        h["A_3_0"], h["B_0_3"] = 1e-8, -1e-8
    return h


def profile(dx, dy, fwhm: float, kind: str, beta: float, ellipticity: float, angle: float):
    """Unit-peak star profile sampled at pixel centres; ``fwhm`` is the geometric mean of the
    axes."""
    q = 1.0 - ellipticity
    fa, fb = fwhm / math.sqrt(q), fwhm * math.sqrt(q)
    c, s = math.cos(angle), math.sin(angle)
    u, v = dx * c + dy * s, -dx * s + dy * c
    if kind == "gaussian":
        sa, sb = fa / GAUSS_FWHM, fb / GAUSS_FWHM
        return np.exp(-0.5 * ((u / sa) ** 2 + (v / sb) ** 2))
    k = 2.0 * math.sqrt(2.0 ** (1.0 / beta) - 1.0)
    return (1.0 + (u / (fa / k)) ** 2 + (v / (fb / k)) ** 2) ** (-beta)


def star_positions(
    shape: tuple[int, int], n_stars: int, rng: np.random.Generator, margin: int = 30
):
    """Stars on a jittered grid at least ~40 px apart, so every one is isolated."""
    rows, cols = shape
    ny = max(1, int(math.sqrt(n_stars * rows / cols)))
    nx = max(1, math.ceil(n_stars / ny))
    ys = np.linspace(margin, rows - 1 - margin, ny)
    xs = np.linspace(margin, cols - 1 - margin, nx)
    grid = [(x, y) for y in ys for x in xs][:n_stars]
    return [(x + rng.uniform(-3, 3), y + rng.uniform(-3, 3)) for x, y in grid]


def star_field(
    shape: tuple[int, int],
    *,
    fwhm: float = 3.5,
    kind: str = "gaussian",
    beta: float = 3.0,
    ellipticity: float = 0.0,
    n_stars: int = 150,
    sky: float = 300.0,
    noise: float = 5.0,
    seed: int = 0,
    noise_seed: int | None = None,
    saturate: float | None = None,
    blob: float = 0.0,
    smooth_noise: bool = False,
) -> np.ndarray:
    """Sky + stars (peaks 60-2000 sigma, plus five 4x-saturation stars when ``saturate``) +
    Gaussian noise of standard deviation ``noise``; float32."""
    rng = np.random.default_rng(seed)
    rows, cols = shape
    image = np.full(shape, sky, dtype=np.float64)
    if blob:
        yy, xx = np.indices(shape)
        image += blob * np.exp(
            -0.5
            * (((xx - 0.3 * cols) / (0.2 * cols)) ** 2 + ((yy - 0.5 * rows) / (0.3 * rows)) ** 2)
        )
    positions = star_positions(shape, n_stars, rng)
    peaks = noise * np.exp(rng.uniform(math.log(60), math.log(2000), len(positions)))
    if saturate is not None:
        peaks = np.minimum(peaks, 0.5 * (saturate - sky))
        peaks[: min(5, len(peaks))] = 4.0 * saturate
    radius = int(6 * fwhm) + 10
    for (x, y), peak in zip(positions, peaks, strict=True):
        x0, x1 = max(0, int(x) - radius), min(cols, int(x) + radius + 1)
        y0, y1 = max(0, int(y) - radius), min(rows, int(y) + radius + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        image[y0:y1, x0:x1] += peak * profile(xx - x, yy - y, fwhm, kind, beta, ellipticity, 0.6)
    nrng = np.random.default_rng(seed + 1000 if noise_seed is None else noise_seed)
    if smooth_noise:
        # Interpolation-like correlation: a [1, 2, 1] / 4 kernel on both axes, rescaled to a
        # standard deviation of ``noise``.
        white = nrng.normal(0.0, 1.0, (rows + 2, cols + 2))
        k = np.array([0.25, 0.5, 0.25])
        tmp = k[0] * white[:, :-2] + k[1] * white[:, 1:-1] + k[2] * white[:, 2:]
        smooth = k[0] * tmp[:-2] + k[1] * tmp[1:-1] + k[2] * tmp[2:]
        image += noise * smooth / float(np.sum(np.outer(k, k) ** 2) ** 0.5)
    else:
        image += nrng.normal(0.0, noise, shape)
    if saturate is not None:
        image = np.minimum(image, saturate)
    return image.astype(np.float32)


def build_engine_dir(
    root: Path,
    *,
    filters: tuple[str, ...] = ("L", "R", "G", "B"),
    shape: tuple[int, int] = (512, 768),
    theta_deg: float = 30.0,
    parity: int = 1,
    sip: bool = True,
    mosaic: bool = False,
    cube: bool = True,
    superl: bool = False,
    receipt: bool = True,
    object_in_header: str | None = None,
    object_in_manifest: str | None = "Example Field",
    noise: float = 5.0,
    noise_factor: dict[str, float] | None = None,
    shapes: dict[str, tuple[int, int]] | None = None,
    nan_border: int = 0,
    nan_corner: int = 0,
    panels: tuple[tuple[int, int, int], ...] = (),
    dated: bool = True,
    **field_options,
) -> Path:
    """An engine-like published directory under ``root`` (created); returns it.

    ``panels`` (mosaic only): (first column, last column + 1, accepted frames) per panel; each
    panel gets a run folder with its accepted-sample map and a master header whose WCS is the
    canvas's shifted by the first column, and the mosaic receipt lists the panels (300 s each).
    """
    root.mkdir(parents=True, exist_ok=True)
    if receipt:
        (root / "receipt.json").write_text(
            json.dumps({"receiptId": "sha256:synthetic", "execution": {}})
        )
    names = list(filters) + (["SuperL"] if superl else [])
    target_dir = "SYNTHETIC"
    planes = {}
    for index, name in enumerate(names):
        grid = (shapes or {}).get(name, shape)
        h = wcs_header(grid, theta_deg=theta_deg, parity=parity, sip=sip)
        h["IMAGETYP"] = "Master Light"
        h["FILTER"] = name
        h["EXPTIME"] = 300.0
        if object_in_header:
            h["OBJECT"] = object_in_header
        if mosaic:
            h["OAFMOSAI"] = "ultra-fast-wbpp-canvas-mosaic-v5"
            h["OAFNPANL"] = 2
        else:
            h["OAFINTTM"] = 300.0 * (20 + index)
            h["OAFNFRM"] = 20 + index
        sigma = noise * (noise_factor or {}).get(name, 1.0)
        data = star_field(grid, noise=sigma, noise_seed=100 + index, **field_options)
        if nan_border:
            data[:nan_border, :] = np.nan
            data[:, :nan_border] = np.nan
        if nan_corner:  # no data in the first rows and columns of the array (FITS rows 1.. n)
            data[:nan_corner, :nan_corner] = np.nan
        fits.writeto(root / f"{name}.fits", data, h)
        planes[name] = data
        cov_header = fits.Header()
        cov_header["FILTER"] = name
        coverage = np.where(np.isfinite(data), 1.0, 0.0).astype(np.float32)
        if mosaic:
            d = root / "details" / "mosaics" / name.lower()
            d.mkdir(parents=True, exist_ok=True)
            fits.writeto(d / f"mosaic_{name}_coverage.fits", coverage, h)
            if panels and name != "SuperL":
                listed = []
                for k, (c0, c1, n) in enumerate(panels):
                    key = f"p{k + 1}"
                    run = root / "details" / "runs" / key.upper()
                    (run / "coverage").mkdir(parents=True, exist_ok=True)
                    (run / "products" / name).mkdir(parents=True, exist_ok=True)
                    ph = wcs_header((grid[0], c1 - c0), theta_deg=theta_deg, parity=parity, sip=sip)
                    ph["CRPIX1"] = h["CRPIX1"] - c0
                    ph["FILTER"] = name
                    fits.writeto(
                        run / "products" / name / f"master_light_{name}_wcs.fits",
                        np.zeros((grid[0], c1 - c0), np.float32),
                        ph,
                    )
                    fits.writeto(
                        run / "coverage" / f"{name}_acceptedSampleCount.fits",
                        np.full((grid[0], c1 - c0), float(n), np.float32),
                    )
                    listed.append({"key": key, "exposureSeconds": 300.0, "origin": [c0, 0]})
                (d / "receipt.json").write_text(json.dumps({"panels": listed}))
        elif name != "SuperL":
            d = root / "details" / "runs" / target_dir / "coverage"
            d.mkdir(parents=True, exist_ok=True)
            fits.writeto(d / f"{name}_coverageFraction.fits", coverage, cov_header)
    if object_in_manifest or dated:
        # QC manifest frames with their recorded headers; with ``dated`` also the frame lists the
        # integration used (pixel-pipeline receipt): three 300-s frames per filter, one per night
        # from MJD 61346.5 (the header of the first gives MJD-OBS, the others DATE-OBS / MJD-AVG).
        run = root / "details" / "runs" / target_dir
        (run / "qc").mkdir(parents=True, exist_ok=True)
        frames, groups = [], {}
        if object_in_manifest:
            frames.append(
                {
                    "path": "source/object.fits",
                    "metadata": {
                        "header": {"OBJECT": object_in_manifest},
                        "target": object_in_manifest,
                    },
                }
            )
        for name in (n for n in names if dated and n != "SuperL"):
            sources = []
            for i, key in enumerate(("MJD-OBS", "DATE-OBS", "MJD-AVG")):
                start = 61346.5 + i
                value = {
                    "MJD-OBS": start,
                    "MJD-AVG": start + 150.0 / 86400.0,
                    "DATE-OBS": Time(start, format="mjd").isot,
                }[key]
                path = f"source/{name}_{i}.fits"
                sources.append({"source": path})
                frames.append(
                    {
                        "path": path,
                        "metadata": {"header": {"FILTER": name, "EXPTIME": 300.0, key: value}},
                    }
                )
            groups[name] = {"globalNormalization": {"evidence": {"frames": sources}}}
        (run / "qc" / "manifest.json").write_text(json.dumps({"frames": frames}))
        if groups:
            (run / "receipts").mkdir(parents=True, exist_ok=True)
            (run / "receipts" / "pixel-pipeline.json").write_text(
                json.dumps({"statistics": {"integrationGroups": groups}})
            )
    if (
        cube
        and all(k in planes for k in ("R", "G", "B"))
        and len({planes[k].shape for k in "RGB"}) == 1
    ):
        h = wcs_header(shape, theta_deg=theta_deg, parity=parity, sip=sip)
        fits.writeto(
            root / ("LRGB.fits" if "L" in planes else "RGB.fits"),
            np.stack([planes[k] for k in "RGB"]),
            h,
        )
    return root
