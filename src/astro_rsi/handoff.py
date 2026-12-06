"""Read the folder the preprocessing engine published into a ``Handoff``.

Ultra-Fast WBPP publishes its linear masters at the top level of an output folder, with a
``receipt.json`` beside them and its working records under ``details/``. `read_handoff`
reads the masters' headers, checks every master's SHA-256 against the receipt and finds the
coverage maps. A mosaic master that carries no integration time gets its depth from the
panels' accepted-sample maps (`mosaic_depth`). `read_loose_masters` reads a folder of linear
masters that has no receipt, so nothing in it can be verified.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.time import Time
from astropy.wcs import WCS, FITSFixedWarning

from .contracts import EMISSION_LINES, Channel, ChannelRole, Handoff

_ROLES: dict[str, ChannelRole] = {
    "l": "luminance",
    "lum": "luminance",
    "luminance": "luminance",
    "r": "red",
    "red": "red",
    "g": "green",
    "green": "green",
    "b": "blue",
    "blue": "blue",
    "superl": "super_luminance",
}
# The keywords that make up a WCS, compared between masters to decide whether they share a grid.
_WCS_NUMERIC = re.compile(
    r"^(CRVAL\d|CRPIX\d|CD\d_\d|PC\d_\d|CDELT\d|A_\d_\d|B_\d_\d|AP_\d_\d|BP_\d_\d)$"
)
_WCS_TEXT = ("CTYPE1", "CTYPE2", "A_ORDER", "B_ORDER", "AP_ORDER", "BP_ORDER")
# The first "OBJECT" value in a QC manifest, found without parsing the whole (large) file.
_OBJECT = re.compile(r'"OBJECT"\s*:\s*("(?:[^"\\]|\\.)*")')

LOOSE_PROVENANCE = "not an engine output: provenance unknown (loose masters read without a receipt)"
DEPTH_STEP = 16  # grid step (canvas pixels) on which mosaic depth is sampled


def channel_role(name: str) -> ChannelRole:
    """The role of a filter token: luminance, red, green, blue, narrowband, ... or "other"."""
    key = name.strip().lower()
    if key in _ROLES:
        return _ROLES[key]
    return "narrowband" if key in EMISSION_LINES else "other"


# --------------------------------------------------------------------------
# Headers
# --------------------------------------------------------------------------


def _cd_matrix(header: fits.Header) -> tuple[float, float, float, float] | None:
    """(CD1_1, CD1_2, CD2_1, CD2_2) from CD keywords or PC x CDELT; None without a WCS."""
    if all(f"CD{i}_{j}" in header for i in (1, 2) for j in (1, 2)):
        cd = [float(header[f"CD{i}_{j}"]) for i in (1, 2) for j in (1, 2)]
        return cd[0], cd[1], cd[2], cd[3]
    if "CDELT1" in header and "CDELT2" in header:
        pc = [
            float(header.get(f"PC{i}_{j}", 1.0 if i == j else 0.0)) for i in (1, 2) for j in (1, 2)
        ]
        d1, d2 = float(header["CDELT1"]), float(header["CDELT2"])
        return (pc[0] * d1, pc[1] * d1, pc[2] * d2, pc[3] * d2)
    return None


def _signs(cd: tuple[float, float, float, float] | None) -> str:
    """The signs of the CD matrix as "+" and "-"; zero is written "-" because PixInsight 1.9.5
    treats CD1_2 == 0 like a negative one."""
    return "" if cd is None else "".join("+" if v > 0 else "-" for v in cd)


def _same_value(a: object, b: object) -> bool:
    """Numbers equal to 1e-9 relative (or 1e-15 absolute); anything else equal as text."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        a, b = float(a), float(b)
        return abs(a - b) <= 1e-9 * max(abs(a), abs(b)) or abs(a - b) <= 1e-15
    return str(a).strip() == str(b).strip()


def _wcs_keys(header: fits.Header) -> dict[str, object]:
    """The header's WCS keywords and their values."""
    return {k: header[k] for k in header if k and (_WCS_NUMERIC.match(k) or k in _WCS_TEXT)}


def _same_wcs(a: fits.Header, b: fits.Header) -> bool:
    """True when both headers hold the same WCS keywords with the same values."""
    keys_a, keys_b = _wcs_keys(a), _wcs_keys(b)
    return keys_a.keys() == keys_b.keys() and all(_same_value(keys_a[k], keys_b[k]) for k in keys_a)


def _same_grid(channels: list[Channel], headers: list[fits.Header]) -> bool:
    """True when every master has the first one's shape and WCS."""
    return all(
        c.shape == channels[0].shape and _same_wcs(h, headers[0])
        for c, h in zip(channels, headers, strict=True)
    )


def _master_header(path: Path) -> fits.Header:
    """The header of a top-level master, after checking the file holds every byte of its data;
    ValueError for an unreadable or truncated file (it is never silently skipped)."""
    try:
        with warnings.catch_warnings():
            # astropy warns about truncation; the size check below decides.
            warnings.simplefilter("ignore")
            with fits.open(path, memmap=False, lazy_load_hdus=True) as hdul:
                hdu = hdul[0]
                header = hdu.header.copy()
                start = int(hdu.fileinfo()["datLoc"])
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise ValueError(
            f"{path.name}: unreadable master FITS ({exc.__class__.__name__}: {exc})"
        ) from None
    naxis = int(header.get("NAXIS", 0))
    need = (
        abs(int(header.get("BITPIX", 8)))
        // 8
        * math.prod(int(header.get(f"NAXIS{i}", 0)) for i in range(1, naxis + 1))
    )
    have = path.stat().st_size - start
    if naxis and have < need:
        raise ValueError(f"{path.name}: truncated master FITS ({have} of {need} data bytes)")
    return header


def _channel(path: Path, header: fits.Header, name: str) -> Channel:
    """A ``Channel`` from a master's header; integration time and frame count come only from
    the engine's ``OAFINTTM`` / ``OAFNFRM`` keywords."""
    cd = _cd_matrix(header)
    scale = math.sqrt(abs(cd[0] * cd[3] - cd[1] * cd[2])) * 3600.0 if cd else None
    seconds = header.get("OAFINTTM")
    frames = header.get("OAFNFRM")
    ctype = str(header.get("CTYPE1", ""))
    return Channel(
        name=name,
        role=channel_role(name),
        path=path,
        shape=(int(header["NAXIS2"]), int(header["NAXIS1"])),
        integration_seconds=float(seconds) if seconds is not None else None,
        frame_count=int(frames) if frames is not None else None,
        pixel_scale_arcsec=scale,
        wcs_signs=_signs(cd),
        has_sip=ctype.endswith("-SIP") or "A_ORDER" in header,
    )


@dataclass
class _Masters:
    """The mono masters of a folder as they are read, in file-name order."""

    channels: list[Channel] = field(default_factory=list)
    headers: list[fits.Header] = field(default_factory=list)
    mosaic: bool = False
    target: str | None = None  # the first non-empty OBJECT

    def add(self, path: Path, header: fits.Header, name: str) -> None:
        self.channels.append(_channel(path, header, name))
        self.headers.append(header)
        self.mosaic = self.mosaic or "OAFMOSAI" in header
        if self.target is None and str(header.get("OBJECT", "")).strip():
            self.target = str(header["OBJECT"]).strip()


# --------------------------------------------------------------------------
# The engine's receipt and records
# --------------------------------------------------------------------------


def _read_receipt(root: Path) -> dict:
    """The parsed ``receipt.json`` of an engine output folder; ValueError when the folder is not
    one, or when the receipt says the run did not publish verified masters (``success`` false or
    an ``UNSOLVED`` state)."""
    if not root.is_dir():
        raise ValueError(f"{root.name}: not a directory")
    receipt_path = root / "receipt.json"
    if not receipt_path.is_file():
        raise ValueError(f"{root.name}: no receipt.json, not an Ultra-Fast WBPP output")
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{root.name}: receipt.json is unreadable: {exc}") from exc
    if not isinstance(receipt, dict):
        raise ValueError(f"{root.name}: receipt.json is not a JSON object")
    state = str(receipt.get("state", ""))
    if receipt.get("success") is False or state.upper().startswith("UNSOLVED"):
        raise ValueError(
            f"{root.name}: the engine's receipt says the run did not publish verified masters "
            f"(state {state or 'unknown'}, code {receipt.get('code', 'unknown')}); refusing it"
        )
    return receipt


def _recorded_hashes(receipt: dict) -> dict[str, str]:
    """File name -> SHA-256 (hex) of the top-level products the engine's receipt records
    (``finalProducts.artifacts`` and ``guiArtifacts``); empty when it records none."""
    out: dict[str, str] = {}
    final = receipt.get("finalProducts")
    if not isinstance(final, dict):
        return out
    for key in ("artifacts", "guiArtifacts"):
        for entry in final.get(key) or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get("relativePath") or entry.get("path")
            digest = entry.get("sha256")
            if isinstance(name, str) and "/" not in name and isinstance(digest, str) and digest:
                out[name] = digest.split(":", 1)[-1].lower()
    return out


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_masters(paths: list[Path], hashes: dict[str, str]) -> bool | None:
    """True when every master's SHA-256 equals the receipt's; None when the receipt records no
    hashes; ValueError for a mismatch or a master the receipt does not list."""
    if not hashes:
        return None
    for path in paths:
        recorded = hashes.get(path.name)
        if recorded is None:
            raise ValueError(
                f"{path.name}: the engine's receipt records hashes but not this file's"
            )
        if _sha256(path) != recorded:
            raise ValueError(
                f"{path.name}: SHA-256 differs from the engine's receipt: "
                "the master changed after publication"
            )
    return True


def _object_from_manifests(root: Path) -> str | None:
    """The first OBJECT recorded in a run's QC manifest, or None."""
    runs = root / "details" / "runs"
    if not runs.is_dir():
        return None
    for manifest in sorted(runs.glob("*/qc/manifest.json")):
        try:
            match = _OBJECT.search(manifest.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if match:
            value = str(json.loads(match.group(1))).strip()
            if value:
                return value
    return None


def _coverage(root: Path, name: str, shape: tuple[int, int], mosaic: bool) -> Path | None:
    """The coverage map of channel ``name`` when one of the master's shape exists."""
    if mosaic:
        candidates = [root / "details" / "mosaics" / name.lower() / f"mosaic_{name}_coverage.fits"]
    else:
        candidates = sorted(
            (root / "details" / "runs").glob(f"*/coverage/{name}_coverageFraction.fits")
        )
    for path in candidates:
        if not path.is_file():
            continue
        try:
            header = fits.getheader(path, memmap=False)
        except OSError:
            continue
        if (int(header.get("NAXIS2", -1)), int(header.get("NAXIS1", -1))) == shape:
            return path
    return None


def _panel_runs(root: Path) -> dict[str, Path]:
    """Run (panel) key in lower case -> its folder under ``details/runs``."""
    runs = root / "details" / "runs"
    return {d.name.lower(): d for d in runs.iterdir() if d.is_dir()} if runs.is_dir() else {}


# --------------------------------------------------------------------------
# Mosaic depth from the per-panel accepted-sample maps
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class MosaicDepth:
    """Depth of a mosaic master. At each sampled covered canvas pixel the depth is the sum over
    panels of that panel's accepted frames there (and of frames x exposure); the values are
    medians over those pixels, with the 5th and 95th percentiles of the frame count."""

    frames_median: float
    seconds_median: float
    frames_p5: float
    frames_p95: float
    panels: int
    samples: int  # covered canvas pixels the medians rest on
    step: int


def _celestial_wcs(header: fits.Header) -> WCS:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FITSFixedWarning)
        return WCS(header, naxis=2, relax=True)


def _covered_sky(master: Path, step: int) -> tuple[np.ndarray, np.ndarray] | None:
    """RA and Dec of the finite canvas pixels on a grid of ``step``; None when none is finite."""
    with fits.open(master, memmap=False) as hdul:
        canvas_header = hdul[0].header
        finite = np.isfinite(np.asarray(hdul[0].section[::step, ::step], dtype=np.float32))
    rows, cols = np.nonzero(finite)
    if rows.size == 0:
        return None
    ra, dec = _celestial_wcs(canvas_header).all_pix2world(cols * step, rows * step, 0)
    return ra, dec


def _panel_frames(run: Path, name: str, ra: np.ndarray, dec: np.ndarray) -> np.ndarray | None:
    """One panel's accepted frames at each sky position (0 outside the panel); None when its
    map or master is missing or their shapes differ."""
    counts_path = run / "coverage" / f"{name}_acceptedSampleCount.fits"
    product = run / "products" / name / f"master_light_{name}_wcs.fits"
    if not counts_path.is_file() or not product.is_file():
        return None
    panel_header = fits.getheader(product, memmap=False)
    counts = fits.getdata(counts_path, memmap=False).astype(np.float32)
    if counts.shape != (int(panel_header["NAXIS2"]), int(panel_header["NAXIS1"])):
        return None
    x, y = _celestial_wcs(panel_header).all_world2pix(ra, dec, 0)
    ix, iy = np.rint(x), np.rint(y)
    inside = (
        np.isfinite(ix)
        & np.isfinite(iy)
        & (ix >= 0)
        & (iy >= 0)
        & (ix < counts.shape[1])
        & (iy < counts.shape[0])
    )
    frames = np.zeros(ra.size)
    frames[inside] = counts[iy[inside].astype(int), ix[inside].astype(int)]
    return np.where(np.isfinite(frames), frames, 0.0)


def mosaic_depth(root: Path, master: Path, name: str, step: int = DEPTH_STEP) -> MosaicDepth | None:
    """Depth of the mosaic master ``master`` of filter ``name``, from the panels the mosaic's
    receipt lists: each panel's ``<NAME>_acceptedSampleCount`` map, placed on the canvas through
    the panel master's WCS. None when any panel's map, WCS or exposure is missing: depth is not
    assumed."""
    root = Path(root)
    receipt = root / "details" / "mosaics" / name.lower() / "receipt.json"
    try:
        panels = json.loads(receipt.read_text(encoding="utf-8")).get("panels")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(panels, list) or not panels:
        return None
    runs = _panel_runs(root)
    sky = _covered_sky(master, step)
    if sky is None:
        return None
    ra, dec = sky
    frames = np.zeros(ra.size)
    seconds = np.zeros(ra.size)
    for panel in panels:
        key = str(panel.get("key", "")).lower() if isinstance(panel, dict) else ""
        exposure = panel.get("exposureSeconds") if isinstance(panel, dict) else None
        run = runs.get(key)
        if run is None or not isinstance(exposure, (int, float)) or not exposure > 0:
            return None
        got = _panel_frames(run, name, ra, dec)
        if got is None:
            return None
        frames += got
        seconds += got * float(exposure)
    return MosaicDepth(
        frames_median=float(np.median(frames)),
        seconds_median=float(np.median(seconds)),
        frames_p5=float(np.percentile(frames, 5)),
        frames_p95=float(np.percentile(frames, 95)),
        panels=len(panels),
        samples=int(ra.size),
        step=step,
    )


def _with_mosaic_depth(root: Path, channels: list[Channel]) -> list[Channel]:
    """Channels without integration time take it, and their frame count, from `mosaic_depth`
    when every panel's map is there; the super luminance is left as it is."""
    out = []
    for c in channels:
        depth = None
        if c.integration_seconds is None and c.role != "super_luminance":
            depth = mosaic_depth(root, c.path, c.name)
        if depth is None:
            out.append(c)
            continue
        out.append(
            replace(
                c,
                integration_seconds=depth.seconds_median,
                frame_count=int(round(depth.frames_median)),
            )
        )
    return out


# --------------------------------------------------------------------------
# Reading a folder
# --------------------------------------------------------------------------


def _read_engine_masters(root: Path, paths: list[Path]) -> tuple[_Masters, Path | None]:
    """The mono masters of an engine output folder and its colour cube (the 3-plane FITS,
    ``LRGB`` or ``RGB`` preferred). A master is named by its FILTER keyword, else its file name."""
    masters = _Masters()
    color_cube: Path | None = None
    for path in paths:
        header = _master_header(path)
        naxis = int(header.get("NAXIS", 0))
        if naxis == 3 and int(header.get("NAXIS3", 0)) == 3:
            if color_cube is None or path.stem in ("LRGB", "RGB"):
                color_cube = path
            continue
        if naxis != 2:
            continue
        name = str(header.get("FILTER", path.stem)).strip() or path.stem
        masters.add(path, header, name)
    if not masters.channels:
        raise ValueError(f"{root.name}: no mono master FITS at the top level")
    return masters, color_cube


def read_handoff(root: Path) -> Handoff:
    """Read the engine's output folder; ValueError when it is not one or a master fails its check.

    A mosaic master without ``OAFINTTM`` / ``OAFNFRM`` takes its integration time and frame
    count from `mosaic_depth` (medians over covered pixels) when every panel's map is there.
    """
    root = Path(root)
    receipt = _read_receipt(root)
    receipt_id = receipt.get("receiptId")
    paths = sorted(root.glob("*.fits"))
    masters, color_cube = _read_engine_masters(root, paths)
    verified = _verify_masters(paths, _recorded_hashes(receipt))
    target = masters.target
    if target is None:
        target = _object_from_manifests(root)
    channels = masters.channels
    if masters.mosaic:
        channels = _with_mosaic_depth(root, channels)
    coverage: dict[str, Path] = {}
    for c in channels:
        found = _coverage(root, c.name, c.shape, masters.mosaic)
        if found is not None:
            coverage[c.name] = found
    return Handoff(
        root=root,
        receipt_id=str(receipt_id) if receipt_id is not None else None,
        target=target,
        channels=tuple(channels),
        color_cube=color_cube,
        is_mosaic=masters.mosaic,
        same_grid=_same_grid(channels, masters.headers),
        coverage=coverage,
        masters_verified=verified,
    )


def read_loose_masters(folder: Path, names: Mapping[str, str] | None = None) -> Handoff:
    """A folder of linear mono masters the engine did not publish (``receipt_id`` None).

    Without ``names`` every 2-D FITS at the top level is a channel named by its FILTER keyword
    (a file without one is refused, not guessed). With ``names`` (file name -> filter token, e.g.
    ``{"nebula_O_linear.fits": "OIII"}``) exactly those files are read under those tokens.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"{folder.name}: not a directory")
    if names is not None:
        if not names:
            raise ValueError("loose masters: the file-name mapping is empty")
        paths = [folder / n for n in names]
        missing = [p.name for p in paths if not p.is_file()]
        if missing:
            raise ValueError(
                f"loose masters: no such file(s) in {folder.name}: {', '.join(missing)}"
            )
    else:
        paths = sorted(folder.glob("*.fits"))
    masters = _Masters()
    for path in paths:
        header = _master_header(path)
        if int(header.get("NAXIS", 0)) != 2:
            if names is not None:
                raise ValueError(f"loose masters: {path.name} is not a mono 2-D image")
            continue
        masters.add(path, header, _loose_name(path, header, names))
    if not masters.channels:
        raise ValueError(f"{folder.name}: no mono master FITS at the top level")
    tokens = [c.name for c in masters.channels]
    repeated = sorted({t for t in tokens if tokens.count(t) > 1})
    if repeated:
        raise ValueError(
            f"loose masters: filter token(s) used by more than one file: {', '.join(repeated)}"
        )
    return Handoff(
        root=folder,
        receipt_id=None,
        target=masters.target,
        channels=tuple(masters.channels),
        color_cube=None,
        is_mosaic=masters.mosaic,
        same_grid=_same_grid(masters.channels, masters.headers),
        coverage={},
    )


def _loose_name(path: Path, header: fits.Header, names: Mapping[str, str] | None) -> str:
    """The filter token of a loose master: the one given for its file, else its FILTER keyword."""
    if names is not None:
        name = str(names[path.name]).strip()
    else:
        name = str(header.get("FILTER", "")).strip()
        if not name:
            raise ValueError(
                f"loose masters: {path.name} has no FILTER keyword; name its channel explicitly"
            )
    if not name:
        raise ValueError(f"loose masters: empty filter token for {path.name}")
    return name


# --------------------------------------------------------------------------
# Observation dates of the integrated frames
# --------------------------------------------------------------------------


def _frame_lists(pipeline: object) -> dict[str, list[str]]:
    """Filter token -> source paths of the frames each integration group integrated."""
    out: dict[str, list[str]] = {}
    groups = (
        ((pipeline or {}).get("statistics") or {}).get("integrationGroups") or {}
        if isinstance(pipeline, dict)
        else {}
    )
    for token, group in groups.items():
        frames = (((group or {}).get("globalNormalization") or {}).get("evidence") or {}).get(
            "frames"
        )
        if (
            isinstance(frames, list)
            and frames
            and all(isinstance(f, dict) and f.get("source") for f in frames)
        ):
            out[str(token)] = [str(f["source"]) for f in frames]
    return out


def _frame_mid_mjd(header: Mapping[str, object]) -> tuple[float, float] | None:
    """(mid-exposure MJD, exposure seconds) from a frame's recorded header, or None."""
    try:
        seconds = float(header.get("EXPTIME", header.get("EXPOSURE")))  # type: ignore[arg-type]
        if header.get("MJD-AVG") is not None:
            mid = float(header["MJD-AVG"])  # type: ignore[arg-type]
        elif header.get("MJD-OBS") is not None:
            mid = float(header["MJD-OBS"]) + seconds / 2.0 / 86400.0  # type: ignore[arg-type]
        elif header.get("DATE-AVG") or header.get("DATE-OBS"):
            key = "DATE-AVG" if header.get("DATE-AVG") else "DATE-OBS"
            mid = float(Time(str(header[key]), format="isot", scale="utc").mjd)
            if key == "DATE-OBS":
                mid += seconds / 2.0 / 86400.0
        else:
            return None
    except (TypeError, ValueError):
        return None
    return (mid, seconds) if math.isfinite(mid) and seconds > 0 else None


def frame_dates(root: Path) -> dict[str, list[tuple[float, float]]]:
    """Filter token -> (mid-exposure MJD, seconds) of every frame the engine integrated, over all
    runs (panels) of an engine output.

    The frame lists are each run's ``receipts/pixel-pipeline.json``
    (``statistics.integrationGroups.<F>.globalNormalization.evidence.frames[].source``); the
    dates come from the FITS headers its ``qc/manifest.json`` records for those paths: MJD-AVG;
    else MJD-OBS plus half the exposure; else DATE-AVG; else DATE-OBS (UTC) plus half the
    exposure. A token any of whose integrated frames has no recorded date is left out: no date
    is guessed.
    """
    out: dict[str, list[tuple[float, float]]] = {}
    incomplete: set[str] = set()
    for run in sorted(_panel_runs(Path(root)).values()):
        try:
            pipeline = json.loads(
                (run / "receipts" / "pixel-pipeline.json").read_text(encoding="utf-8")
            )
            manifest = json.loads((run / "qc" / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        headers = {
            str(f.get("path")): ((f.get("metadata") or {}).get("header") or {})
            for f in manifest.get("frames", [])
            if isinstance(f, dict)
        }
        for token, sources in _frame_lists(pipeline).items():
            for source in sources:
                date = _frame_mid_mjd(headers.get(source, {}))
                if date is None:
                    incomplete.add(token)
                else:
                    out.setdefault(token, []).append(date)
    return {k: v for k, v in out.items() if k not in incomplete}


def mean_mjd(dates: list[tuple[float, float]]) -> float | None:
    """Exposure-weighted mean of (mid-exposure MJD, seconds) pairs; None without exposure."""
    total = sum(s for _, s in dates)
    return sum(m * s for m, s in dates) / total if total > 0 else None
