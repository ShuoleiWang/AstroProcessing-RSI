"""Prepare images for PixInsight and read its results back.

- The unit map: PixInsight works on pixels in [0, 1]; the masters are in ADU. One affine map
  serves every channel of a set, so flux ratios between channels survive the round trip.
- The WCS PixInsight 1.9.5 reads correctly: it reads only the TAN part of a solution (no SIP),
  reads a solution with CD1_2 <= 0 mirrored top to bottom, and places image coordinate
  (px, py) at 0-based pixel (px - 0.5, py - 0.5). `tan_header_for_pixinsight` fits a TAN-only
  header and says when the rows must be reversed; the check points test what PixInsight read.
- Create-only FITS and TIFF writing: an existing file is never replaced.
"""

from __future__ import annotations

import math
import os
import uuid
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tifffile
from astropy.io import fits
from astropy.wcs import WCS, FITSFixedWarning

# --------------------------------------------------------------------------
# Unit map
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class UnitMap:
    """The affine map ``unit = (adu - lo) / (hi - lo)`` shared by every channel of a set."""

    lo: float
    hi: float


def fit_unit_map(arrays: Iterable[np.ndarray]) -> UnitMap:
    """One map for all arrays: ``lo`` = 0 when every finite pixel is >= 0 (flux ratios stay
    exact), else the minimum; ``hi`` = the maximum finite pixel."""
    lo, hi, seen = math.inf, -math.inf, False
    for array in arrays:
        values = np.asarray(array)
        finite = np.isfinite(values)
        if finite.any():
            seen = True
            lo = min(lo, float(values[finite].min()))
            hi = max(hi, float(values[finite].max()))
    if not seen:
        raise ValueError("no finite pixel to fit a unit map to")
    lo = min(lo, 0.0)
    if not hi > lo:
        hi = lo + 1.0
    return UnitMap(lo=lo, hi=hi)


def to_unit(adu: np.ndarray, unit_map: UnitMap) -> tuple[np.ndarray, np.ndarray]:
    """ADU -> float32 in [0, 1]; non-finite pixels become 0 and are returned as a mask.

    Round trip ``to_adu(to_unit(a))`` differs from float32 ``a`` by at most
    ``2**-24 * ((hi - lo) + |a|)``: half a float32 step of the unit value scaled
    back, plus the final rounding to float32.
    """
    values = np.asarray(adu, dtype=np.float64)
    mask = ~np.isfinite(values)
    lo, hi = unit_map.lo, unit_map.hi
    unit = (np.where(mask, lo, values) - lo) / (hi - lo)
    if unit.size and (unit.min() < 0.0 or unit.max() > 1.0):
        raise ValueError("pixels outside the unit map; fit the map on every channel of the set")
    return unit.astype(np.float32), mask


def to_adu(unit: np.ndarray, unit_map: UnitMap, nan_mask: np.ndarray | None = None) -> np.ndarray:
    """Unit -> float32 ADU; pixels under ``nan_mask`` become NaN again."""
    lo, hi = unit_map.lo, unit_map.hi
    adu = (np.asarray(unit, dtype=np.float64) * (hi - lo) + lo).astype(np.float32)
    if nan_mask is not None:
        adu[np.broadcast_to(nan_mask, adu.shape)] = np.nan
    return adu


# --------------------------------------------------------------------------
# WCS for PixInsight 1.9.5
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class TanForPi:
    """A TAN-only CD-form WCS fitted to the full solution, for the file as written for PixInsight.

    ``full`` is the original solution (with SIP) that check points are taken from.
    """

    header: fits.Header
    flip_rows: bool
    max_residual_arcsec: float
    full: WCS = field(repr=False, compare=False)


def _celestial(header_or_wcs: fits.Header | WCS) -> WCS:
    """The two celestial axes of a WCS, or of the WCS a header holds."""
    if isinstance(header_or_wcs, WCS):
        return header_or_wcs.celestial
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FITSFixedWarning)
        return WCS(header_or_wcs, naxis=2, relax=True)


def _gnomonic(
    ra: np.ndarray, dec: np.ndarray, ra0: float, dec0: float
) -> tuple[np.ndarray, np.ndarray]:
    """Standard coordinates (degrees) of a TAN projection about (ra0, dec0)."""
    a, d, a0, d0 = map(np.radians, (ra, dec, ra0, dec0))
    cos_c = np.sin(d) * np.sin(d0) + np.cos(d) * np.cos(d0) * np.cos(a - a0)
    xi = np.cos(d) * np.sin(a - a0) / cos_c
    eta = (np.sin(d) * np.cos(d0) - np.cos(d) * np.sin(d0) * np.cos(a - a0)) / cos_c
    return np.degrees(xi), np.degrees(eta)


def _separation_arcsec(
    ra1: np.ndarray, dec1: np.ndarray, ra2: np.ndarray, dec2: np.ndarray
) -> np.ndarray:
    """Angular distance in arcsec between two sets of positions in degrees (haversine)."""
    a1, d1, a2, d2 = map(np.radians, (ra1, dec1, ra2, dec2))
    h = np.sin((d2 - d1) / 2) ** 2 + np.cos(d1) * np.cos(d2) * np.sin((a2 - a1) / 2) ** 2
    return np.degrees(2 * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))) * 3600.0


def _grid(shape: tuple[int, int], n: int = 9) -> tuple[np.ndarray, np.ndarray]:
    """x and y of an n x n grid of 0-based pixel positions from corner to corner."""
    rows, cols = shape
    x, y = np.meshgrid(np.linspace(0, cols - 1, n), np.linspace(0, rows - 1, n))
    return x.ravel(), y.ravel()


def tan_header_for_pixinsight(header_or_wcs: fits.Header | WCS, shape: tuple[int, int]) -> TanForPi:
    """Least-squares TAN fit (CRVAL kept, CD and CRPIX fitted) to the full solution over a 9x9
    grid; rows are to be reversed when the fitted CD1_2 <= 0, and the header then describes
    the reversed image."""
    full = _celestial(header_or_wcs)
    ctypes = [str(c) for c in full.wcs.ctype]
    if len(ctypes) != 2 or not all(c[5:8] == "TAN" for c in ctypes):
        raise ValueError(f"not a TAN solution: {ctypes}")
    rows, cols = int(shape[0]), int(shape[1])
    x, y = _grid((rows, cols))
    ra, dec = full.all_pix2world(x, y, 0)
    ra0, dec0 = (float(v) for v in full.wcs.crval)
    xi, eta = _gnomonic(ra, dec, ra0, dec0)
    design = np.column_stack([x + 1.0, y + 1.0, np.ones_like(x)])  # FITS 1-based pixels
    (c11, c12, t1), *_ = np.linalg.lstsq(design, xi, rcond=None)
    (c21, c22, t2), *_ = np.linalg.lstsq(design, eta, rcond=None)
    cd = np.array([[c11, c12], [c21, c22]])
    crpix = -np.linalg.solve(cd, np.array([t1, t2]))

    h = fits.Header()  # the CD-form header PixInsight reads
    h["WCSAXES"] = 2
    h["CTYPE1"], h["CTYPE2"] = "RA---TAN", "DEC--TAN"
    h["CUNIT1"], h["CUNIT2"] = "deg", "deg"
    h["CRVAL1"], h["CRVAL2"] = ra0, dec0
    h["CRPIX1"], h["CRPIX2"] = float(crpix[0]), float(crpix[1])
    h["CD1_1"], h["CD1_2"], h["CD2_1"], h["CD2_2"] = (float(v) for v in cd.ravel())
    h["RADESYS"] = str(full.wcs.radesys or "ICRS")
    fitted = _celestial(h)
    ra_t, dec_t = fitted.all_pix2world(x, y, 0)
    residual = float(np.max(_separation_arcsec(ra, dec, ra_t, dec_t)))

    flip = not h["CD1_2"] > 0
    if flip:
        h["CD1_2"], h["CD2_2"] = -h["CD1_2"], -h["CD2_2"]
        h["CRPIX2"] = rows + 1.0 - h["CRPIX2"]
        if not h["CD1_2"] > 0:
            raise ValueError("CD1_2 is 0: PixInsight 1.9.5 reads the solution mirrored either way")
    return TanForPi(header=h, flip_rows=flip, max_residual_arcsec=residual, full=full)


def _full_solution_at(
    tan: TanForPi, x: float, y: float, rows: int
) -> tuple[np.ndarray, np.ndarray]:
    """RA and Dec from the full solution of PixInsight image coordinate (x, y) of the file as
    written, whose rows may be reversed."""
    row = y - 0.5
    if tan.flip_rows:
        row = rows - 1 - row
    return tan.full.all_pix2world(x - 0.5, row, 0)


def wcs_check_points(
    tan: TanForPi, shape: tuple[int, int], *, written: bool = False
) -> list[dict[str, float]]:
    """Five PixInsight image coordinates of the file as written (the centre and the corners at
    10 % and 90 % of each axis) with their RA/Dec.

    ``written=False``: RA/Dec from the full solution (with SIP), so a check also includes the TAN
    fit's own residual. ``written=True``: RA/Dec from the TAN header as written, the only thing
    PixInsight reads, so a check tests the reading convention alone (to 0.1 arcsec; a half-pixel
    error is 0.3 arcsec at 0.65 arcsec/px)."""
    rows, cols = int(shape[0]), int(shape[1])
    as_written = _celestial(tan.header) if written else None
    points = []
    for fx, fy in ((0.5, 0.5), (0.1, 0.1), (0.9, 0.1), (0.1, 0.9), (0.9, 0.9)):
        x, y = fx * cols, fy * rows
        if as_written is not None:
            ra, dec = as_written.all_pix2world(x - 0.5, y - 0.5, 0)
        else:
            ra, dec = _full_solution_at(tan, x, y, rows)
        points.append({"x": float(x), "y": float(y), "ra_deg": float(ra), "dec_deg": float(dec)})
    return points


# --------------------------------------------------------------------------
# Create-only I/O
# --------------------------------------------------------------------------


def _create_only(path: Path, write: Callable[[Path], None]) -> Path:
    """Write through a temporary name in the same directory, then link it into place;
    refuses an existing path."""
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"refusing to overwrite {path.name}")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"no directory for {path.name}")
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    try:
        write(tmp)
        try:
            os.link(tmp, path)  # atomic and fails if the name appeared meanwhile
        except FileExistsError:
            raise FileExistsError(f"refusing to overwrite {path.name}") from None
        except OSError:  # a file system without hard links, such as exFAT
            if path.exists():
                raise FileExistsError(f"refusing to overwrite {path.name}") from None
            os.rename(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


def read_fits(path: Path) -> tuple[np.ndarray, fits.Header]:
    """The first image HDU as native float32, with its header."""
    with fits.open(Path(path), memmap=False) as hdul:
        for hdu in hdul:
            if hdu.data is not None:
                return np.asarray(hdu.data, dtype=np.float32), hdu.header.copy()
    raise ValueError(f"{Path(path).name}: no image data")


def _check_unit(values: np.ndarray, what: str) -> None:
    """ValueError unless every value is finite and in [0, 1]."""
    if not np.isfinite(values).all():
        raise ValueError(f"{what}: non-finite pixels")
    if values.size and (values.min() < 0.0 or values.max() > 1.0):
        raise ValueError(f"{what}: values outside [0, 1]")


def write_unit_fits(path: Path, unit: np.ndarray, tan: TanForPi | None) -> Path:
    """Float32 [0, 1] FITS for PixInsight (H x W or C x H x W) with ``tan``'s header, rows
    reversed when ``tan.flip_rows``."""
    data = np.asarray(unit, dtype=np.float32)
    if data.ndim not in (2, 3):
        raise ValueError("unit image must be H x W or C x H x W")
    _check_unit(data, Path(path).name)
    if tan is not None and tan.flip_rows:
        data = data[..., ::-1, :]
    header = fits.Header() if tan is None else tan.header.copy()
    hdu = fits.PrimaryHDU(np.ascontiguousarray(data), header)
    return _create_only(path, lambda tmp: hdu.writeto(tmp))


def read_unit_fits(path: Path, flip_rows: bool) -> np.ndarray:
    """A unit image written by PixInsight, with the row reversal undone."""
    data, _ = read_fits(path)
    return np.ascontiguousarray(data[..., ::-1, :]) if flip_rows else data


def write_adu_fits(
    path: Path,
    adu: np.ndarray,
    original_header: fits.Header,
    history: str = "AstroProcessing-RSI: pixels written back in ADU",
) -> Path:
    """Float32 ADU FITS with the engine's full header and WCS, plus a HISTORY line."""
    data = np.asarray(adu, dtype=np.float32)
    header = original_header.copy()
    expected = tuple(int(header.get(f"NAXIS{i}", -1)) for i in range(data.ndim, 0, -1))
    if "NAXIS" in header and (int(header["NAXIS"]) != data.ndim or expected != data.shape):
        raise ValueError(f"data shape {data.shape} does not match the header's {expected}")
    for key in ("CHECKSUM", "DATASUM", "BZERO", "BSCALE", "BLANK"):
        header.remove(key, ignore_missing=True, remove_all=True)
    header.add_history(history)
    hdu = fits.PrimaryHDU(data, header)
    return _create_only(path, lambda tmp: hdu.writeto(tmp))


def write_tiff16(path: Path, display: np.ndarray) -> Path:
    """Display image in [0, 1] (H x W or H x W x 3) as a lossless deflate 16-bit TIFF.

    Converted 256 rows at a time, so a float32 input of N pixels needs only N x 2 bytes more.
    """
    values = np.asarray(display)
    if not (values.ndim == 2 or (values.ndim == 3 and values.shape[2] == 3)):
        raise ValueError("display image must be H x W or H x W x 3")
    data = np.empty(values.shape, np.uint16)
    for r0 in range(0, values.shape[0], 256):
        chunk = values[r0 : r0 + 256].astype(np.float64)
        _check_unit(chunk, Path(path).name)
        data[r0 : r0 + 256] = np.rint(chunk * 65535.0).astype(np.uint16)
    photometric = "rgb" if data.ndim == 3 else "minisblack"
    return _create_only(
        path, lambda tmp: tifffile.imwrite(tmp, data, photometric=photometric, compression="zlib")
    )
