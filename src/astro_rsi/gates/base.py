"""Display images, the gate registry and `run_gates`.

A gate can veto, it cannot approve. Each gate module registers one function
that takes a `DisplayImage` and returns one or more `Measure`s; `run_gates`
turns each into a `GateResult` against the range given for the measure's id
(``gate`` or ``gate:sub``). A value without a range is reported as `NO_RANGE`;
a measure without enough samples, or whose value is not a number, is
`NOT_MEASURED`, which is never a pass.

Display files (TIFF, PNG, JPEG) are read a strip of rows at a time where the
format allows it, so a large picture is never held whole at full resolution.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import BinaryIO, NamedTuple

import imagecodecs
import numpy as np
import tifffile

from ..contracts import GateResult, Range

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)  # Rec. 709 luminance weights
# The gates' lengths in pixels are set at this scale (arcsec per pixel) and
# scale with an image's own pixel scale (`DisplayImage.px`).
REFERENCE_SCALE = 0.648
ROWS_PER_STRIP = 256  # rows per strip when an array is scanned or handed out in pieces


@dataclass(frozen=True, eq=False)
class DisplayImage:
    """A display-referred image: float32 H x W x 3 in [0, 1].

    ``block`` and ``origin`` map this array back to the file it was read from:
    image pixel (r, c) covers source rows ``origin[0] + r * block`` onward.
    Gates report positions in source coordinates.
    """

    rgb: np.ndarray
    pixel_scale_arcsec: float
    block: int = 1
    origin: tuple[int, int] = (0, 0)
    # True where the image holds data; None: every pixel does. Areas without data
    # (mosaic borders that were NaN in the masters) are never sky, stars or clipping.
    valid: np.ndarray | None = None
    # Step between the values the samples can take: 1/255 for 8-bit, 1/65535 for
    # 16-bit samples, divided by the number of samples a pixel averages; 0 for
    # float data or when unknown.
    quantum: float = 0.0

    def __post_init__(self) -> None:
        rgb = np.asarray(self.rgb)
        if rgb.ndim == 2:
            rgb = np.repeat(rgb[..., None], 3, axis=2)
        if rgb.ndim != 3 or rgb.shape[2] != 3:
            raise ValueError(f"display image must be H x W or H x W x 3, got shape {rgb.shape}")
        rgb = np.ascontiguousarray(rgb, dtype=np.float32)
        low, high = _finite_range(rgb)
        if low < 0.0 or high > 1.0:
            raise ValueError(f"display values must lie in [0, 1], got {low}..{high}")
        if not (self.pixel_scale_arcsec > 0 and math.isfinite(self.pixel_scale_arcsec)):
            raise ValueError(
                f"pixel_scale_arcsec must be a positive number, got {self.pixel_scale_arcsec}"
            )
        if self.block < 1:
            raise ValueError("block must be >= 1")
        if not (self.quantum >= 0 and math.isfinite(self.quantum)):
            raise ValueError(f"quantum must be a finite number >= 0, got {self.quantum}")
        rgb.setflags(write=False)
        object.__setattr__(self, "rgb", rgb)
        if self.valid is not None:
            valid = np.ascontiguousarray(self.valid, dtype=bool)
            if valid.shape != rgb.shape[:2]:
                raise ValueError(
                    f"valid mask shape {valid.shape} differs from the image's {rgb.shape[:2]}"
                )
            valid.setflags(write=False)
            object.__setattr__(self, "valid", valid)

    @property
    def shape(self) -> tuple[int, int]:
        """(rows, columns)."""
        return self.rgb.shape[0], self.rgb.shape[1]

    @cached_property
    def luminance(self) -> np.ndarray:
        """Rec. 709 luminance, read-only."""
        y = np.ascontiguousarray(self.rgb @ LUMA, dtype=np.float32)
        y.setflags(write=False)
        return y

    @cached_property
    def valid_mask(self) -> np.ndarray:
        """The valid mask, all True when none was given."""
        if self.valid is not None:
            return self.valid
        mask = np.ones(self.shape, bool)
        mask.setflags(write=False)
        return mask

    @cached_property
    def nonfinite(self) -> int:
        """The number of NaN or infinite samples."""
        finite = sum(
            np.count_nonzero(np.isfinite(self.rgb[r : r + ROWS_PER_STRIP]))
            for r in range(0, self.rgb.shape[0], ROWS_PER_STRIP)
        )
        return int(self.rgb.size - finite)

    def px(self, reference_px: float) -> float:
        """A length given in pixels at REFERENCE_SCALE, in this image's pixels."""
        return reference_px * REFERENCE_SCALE / self.pixel_scale_arcsec

    def to_source(self, row: float, col: float) -> tuple[int, int]:
        """The source-file pixel at the centre of image pixel (row, col)."""
        return (
            int(round(self.origin[0] + (row + 0.5) * self.block - 0.5)),
            int(round(self.origin[1] + (col + 0.5) * self.block - 0.5)),
        )


def _finite_range(rgb: np.ndarray) -> tuple[float, float]:
    """The smallest and largest finite value, a strip at a time (inf, -inf when none)."""
    low, high = math.inf, -math.inf
    for r in range(0, rgb.shape[0], ROWS_PER_STRIP):
        strip = rgb[r : r + ROWS_PER_STRIP]
        finite = strip[np.isfinite(strip)]
        if finite.size:
            low, high = min(low, float(finite.min())), max(high, float(finite.max()))
    return low, high


# --------------------------------------------------------------------------
# Reading 8- and 16-bit TIFF, PNG and JPEG in bounded memory
# --------------------------------------------------------------------------

Rows = Iterator[tuple[int, np.ndarray]]  # (first row, rows x columns x channels)

_DECODED = (".png", ".jpg", ".jpeg")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}  # colour type: grey, RGB, grey + alpha, RGB + alpha
PNG_STRIP_BYTES = 32 << 20  # filtered bytes of a streamed PNG decoded per strip (default)


def _scale_for(dtype: np.dtype) -> float:
    """The factor that maps samples of ``dtype`` to [0, 1]."""
    dtype = np.dtype(dtype)  # either byte order
    if dtype.kind == "u" and dtype.itemsize == 2:
        return 1.0 / 65535.0
    if dtype.kind == "u" and dtype.itemsize == 1:
        return 1.0 / 255.0
    if dtype.kind == "f":
        return 1.0
    raise ValueError(f"unsupported sample type {dtype}")


def _as_hwc(a: np.ndarray) -> np.ndarray:
    """Rows x columns x channels, with a channel axis added to a grey image."""
    if a.ndim == 2:
        return a[..., None]
    if a.ndim == 3 and a.shape[2] in (1, 2, 3, 4):
        return a
    raise ValueError(f"unsupported image layout {a.shape}")


def _rows_array(a: np.ndarray, r0: int, r1: int) -> Rows:
    """Rows r0..r1 of an array in pieces of ROWS_PER_STRIP."""
    for y in range(r0, r1, ROWS_PER_STRIP):
        yield y, a[y : min(y + ROWS_PER_STRIP, r1)]


def _rows_tiff(path: Path, r0: int, r1: int) -> Rows:
    """Rows r0..r1 of a TIFF's first page: memory-mapped when uncompressed, else decoded a
    strip at a time; a tiled or planar page is read whole."""
    tf = tifffile.TiffFile(path)
    try:
        page = tf.pages[0]
        contiguous_rgb = page.planarconfig == 1 and not page.is_tiled
        if page.compression == 1 and page.is_contiguous and contiguous_rgb:
            mapped = tifffile.memmap(path, page=0, mode="r")
            for y, rows in _rows_array(mapped, r0, r1):
                yield y, _as_hwc(np.asarray(rows))
            del mapped
        elif contiguous_rgb:
            yield from _tiff_strips(path, tf, page, r0, r1)
        else:
            whole = page.asarray()
            if page.planarconfig == 2 and whole.ndim == 3:
                whole = np.moveaxis(whole, 0, -1)
            for y, rows in _rows_array(whole, r0, r1):
                yield y, _as_hwc(rows)
    finally:
        tf.close()


def _tiff_strips(
    path: Path, tf: tifffile.TiffFile, page: tifffile.TiffPage, r0: int, r1: int
) -> Rows:
    """Rows r0..r1 of a compressed, contiguous TIFF page, decoding only the strips that cover
    them."""
    rows_per_strip = int(page.rowsperstrip) or page.shape[0]
    handle = tf.filehandle
    for i in range(r0 // rows_per_strip, (r1 - 1) // rows_per_strip + 1):
        handle.seek(page.dataoffsets[i])
        segment, index, segment_shape = page.decode(handle.read(page.databytecounts[i]), i)
        if segment is None:
            raise ValueError(f"{path.name}: a strip could not be decoded")
        first = index[2]
        rows = segment.reshape(segment_shape[1:])
        lo, hi = max(first, r0), min(first + rows.shape[0], r1)
        if lo < hi:
            yield lo, _as_hwc(rows[lo - first : hi - first])


class _PngHeader(NamedTuple):
    height: int
    width: int
    depth: int  # bits per sample
    colour_type: int
    interlace: int


def _png_chunks(f: BinaryIO) -> Iterator[tuple[bytes, bytes]]:
    """(type, data) of each chunk of an open PNG file, up to IEND."""
    if f.read(8) != _PNG_SIGNATURE:
        raise ValueError("not a PNG file")
    while True:
        head = f.read(8)
        if len(head) < 8:
            raise ValueError("PNG file truncated: it ends before IEND")
        length = int.from_bytes(head[:4], "big")
        kind = head[4:]
        data = f.read(length)
        f.read(4)  # CRC (the strip decoder checks the data it is given)
        yield kind, data
        if kind == b"IEND":
            return


def _png_header(path: Path) -> _PngHeader | None:
    """The PNG's IHDR, None when it has none."""
    with open(path, "rb") as f:
        for kind, data in _png_chunks(f):
            if kind == b"IHDR":
                width, height = int.from_bytes(data[0:4], "big"), int.from_bytes(data[4:8], "big")
                return _PngHeader(height, width, data[8], data[9], data[12])
    return None


def _png_streamable(path: Path) -> bool:
    """True for a non-interlaced 8- or 16-bit grey or RGB(A) PNG, which is read in strips."""
    header = _png_header(path)
    return (
        header is not None
        and header.depth in (8, 16)
        and header.colour_type in _PNG_CHANNELS
        and header.interlace == 0
    )


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    """One PNG chunk: length, type, data and CRC."""
    return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")


def _png_filtered_strips(path: Path, stride: int, rows_per_strip: int, r1: int) -> Iterator[bytes]:
    """The filtered rows 0..r1 of a PNG, ``rows_per_strip`` at a time (fewer at r1), inflated
    from the IDAT stream incrementally: memory is one strip, not the image."""
    inflate = zlib.decompressobj()
    strip_bytes = rows_per_strip * stride
    pending = bytearray()
    y = 0
    with open(path, "rb") as f:
        for kind, data in _png_chunks(f):
            if kind != b"IDAT":
                continue
            feed = data
            while feed:
                pending += inflate.decompress(feed, strip_bytes)  # bounded even for one huge IDAT
                feed = inflate.unconsumed_tail
                while len(pending) >= strip_bytes or (
                    len(pending) >= stride and y + len(pending) // stride >= r1
                ):
                    n = min(len(pending) // stride, rows_per_strip, r1 - y)
                    raw = bytes(pending[: n * stride])
                    del pending[: n * stride]
                    yield raw
                    y += n
                    if y >= r1:
                        return


def _decode_png_strip(raw: bytes, n: int, prior: bytes | None, header: _PngHeader) -> np.ndarray:
    """``n`` filtered rows decoded by libpng as a small PNG of their own.

    ``prior`` is the previous strip's last reconstructed row: it goes first, with
    filter None, so that the Up, Average and Paeth filters see their true prior row,
    and is dropped from the result.
    """
    rows = n + (prior is not None)
    ihdr = (
        header.width.to_bytes(4, "big")
        + rows.to_bytes(4, "big")
        + bytes([header.depth, header.colour_type, 0, 0, 0])
    )
    body = (b"\x00" + prior if prior is not None else b"") + raw
    png = (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(body, 0))
        + _png_chunk(b"IEND", b"")
    )
    decoded = _as_hwc(np.asarray(imagecodecs.png_decode(png)))
    return decoded[1:] if prior is not None else decoded


def _rows_png(path: Path, r0: int, r1: int, strip_bytes: int) -> Rows:
    """Rows r0..r1 of a streamable PNG (`_png_streamable`) in strips of about
    ``strip_bytes`` filtered bytes, without decoding the whole image."""
    header = _png_header(path)
    assert header is not None
    stride = 1 + header.width * _PNG_CHANNELS[header.colour_type] * (header.depth // 8)
    prior: bytes | None = None
    y = 0
    for raw in _png_filtered_strips(path, stride, max(1, strip_bytes // stride), r1):
        n = len(raw) // stride
        rows = _decode_png_strip(raw, n, prior, header)
        last = rows[-1]
        prior = (last.astype(">u2") if header.depth == 16 else last).tobytes()
        lo, hi = max(y, r0), min(y + n, r1)
        if lo < hi:
            yield lo, rows[lo - y : hi - y]
        y += n
        if y >= r1:
            return
    if y < r1:
        raise ValueError(f"{path.name}: PNG data end at row {y} of {header.height}")


def _decode(path: Path) -> np.ndarray:
    """A whole PNG (8/16-bit) or JPEG (8-bit) decoded to H x W x C."""
    data = path.read_bytes()
    if path.suffix.lower() == ".png":
        decoded = imagecodecs.png_decode(data)
    else:
        decoded = imagecodecs.jpeg8_decode(data)
    return _as_hwc(np.asarray(decoded))


def display_shape(path: str | Path) -> tuple[int, int]:
    """(rows, columns) of a TIFF, PNG or JPEG file, without decoding its pixels when it can."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".tif", ".tiff"):
        with tifffile.TiffFile(path) as tf:
            page = tf.pages[0]
            if page.planarconfig == 2 and len(page.shape) == 3:
                return tuple(page.shape[1:3])  # type: ignore[return-value]
            return tuple(page.shape[:2])  # type: ignore[return-value]
    if suffix == ".png" and _png_streamable(path):
        return _png_header(path)[:2]  # type: ignore[index]
    if suffix in _DECODED:
        return _decode(path).shape[:2]  # type: ignore[return-value]
    raise ValueError(f"{path.name}: only TIFF, PNG and JPEG are read")


def _raw_rows(path: Path, r0: int, r1: int, decoded: np.ndarray | None, strip_bytes: int) -> Rows:
    """Rows r0..r1 of a display file as stored, as three channels: grey is repeated and
    alpha dropped. ``decoded``: the file already decoded whole, when it was."""
    suffix = path.suffix.lower()
    if decoded is not None:
        rows = _rows_array(decoded, r0, r1)
    elif suffix in (".tif", ".tiff"):
        rows = _rows_tiff(path, r0, r1)
    elif suffix == ".png" and _png_streamable(path):
        rows = _rows_png(path, r0, r1, strip_bytes)
    elif suffix in _DECODED:
        rows = _rows_array(_decode(path), r0, r1)
    else:
        raise ValueError(f"{path.name}: only TIFF, PNG and JPEG are read")
    for y, chunk in rows:
        if chunk.shape[2] in (2, 4):
            chunk = chunk[..., : chunk.shape[2] - 1]
        if chunk.shape[2] == 1:
            chunk = np.repeat(chunk, 3, axis=2)
        yield y, chunk


def read_plane(path: str | Path) -> np.ndarray:
    """A 2-D plane from a FITS (first HDU with data), ``.npy`` or TIFF file, read whole and
    closed."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".fits", ".fit", ".fts"):
        from astropy.io import fits  # astropy is slow to import; only FITS planes need it

        with fits.open(path, memmap=False) as hdus:
            data = next((h.data for h in hdus if h.data is not None), None)
            # one copy, in native byte order (FITS is big-endian), detached from the file
            plane = None if data is None else data.astype(data.dtype.newbyteorder("="))
            del data
    elif suffix == ".npy":
        plane = np.load(path, allow_pickle=False)
    elif suffix in (".tif", ".tiff"):
        plane = tifffile.imread(path)
    else:
        raise ValueError(f"{path.name}: a plane is read from FITS, .npy or TIFF")
    if plane is None or np.squeeze(plane).ndim != 2:
        shape = None if plane is None else plane.shape
        raise ValueError(f"{path.name}: not a 2-D plane ({shape})")
    plane = np.squeeze(plane)
    if plane.dtype.byteorder not in ("=", "|"):
        return plane.astype(plane.dtype.newbyteorder("="))
    return plane


def _file_size(path: Path) -> tuple[np.ndarray | None, int, int]:
    """(the file decoded whole, or None when it is read in strips; rows; columns)."""
    suffix = path.suffix.lower()
    if suffix in _DECODED and not (suffix == ".png" and _png_streamable(path)):
        decoded = _decode(path)
        return decoded, decoded.shape[0], decoded.shape[1]
    return None, *display_shape(path)


def _block_average(
    path: Path,
    window: tuple[int, int, int, int],
    block: int,
    decoded: np.ndarray | None,
    strip_bytes: int,
) -> tuple[np.ndarray, float | None]:
    """The window's block x block means in [0, 1] (float64 sums, float32 result), a strip of
    rows at a time, and the sample scale (None when no row was read)."""
    r0, c0, r1, c1 = window
    n_rows, n_cols = (r1 - r0) // block, (c1 - c0) // block
    out = np.empty((n_rows, n_cols, 3), np.float32)
    pending: list[np.ndarray] = []
    have = 0
    done = 0
    scale = None
    for _, chunk in _raw_rows(path, r0, r1, decoded, strip_bytes):
        if scale is None:
            scale = _scale_for(chunk.dtype)
        pending.append(chunk[:, c0:c1].astype(np.float32))
        have += chunk.shape[0]
        if have >= block:
            stack = np.concatenate(pending, axis=0)
            n = stack.shape[0] // block
            means = (
                stack[: n * block]
                .reshape(n, block, n_cols, block, 3)
                .mean(axis=(1, 3), dtype=np.float64)
            )
            out[done : done + n] = (means * scale).astype(np.float32)
            done += n
            rest = stack[n * block :]
            pending, have = ([rest] if rest.shape[0] else []), rest.shape[0]
    if done != n_rows:
        raise ValueError(f"{path.name}: read {done} of {n_rows} rows")
    np.clip(out, 0.0, 1.0, out=out)
    return out, scale


def _block_valid(
    valid: np.ndarray, size: tuple[int, int], window: tuple[int, int, int, int], block: int
) -> np.ndarray:
    """The file's valid mask cut to the window and reduced to blocks: a block is valid only
    when all its pixels are."""
    valid = np.asarray(valid, bool)
    if valid.shape != size:
        raise ValueError(f"valid mask shape {valid.shape} differs from the file's {size}")
    r0, c0, r1, c1 = window
    n_rows, n_cols = (r1 - r0) // block, (c1 - c0) // block
    return valid[r0:r1, c0:c1].reshape(n_rows, block, n_cols, block).all(axis=(1, 3))


def load_display(
    path: str | Path,
    pixel_scale_arcsec: float,
    *,
    block: int = 1,
    window: tuple[int, int, int, int] | None = None,
    valid: np.ndarray | str | Path | None = None,
    strip_bytes: int = PNG_STRIP_BYTES,
) -> DisplayImage:
    """Read a 16- or 8-bit TIFF, a 16- or 8-bit PNG, or a JPEG as a `DisplayImage`.

    ``window`` = (row0, col0, row1, col1) in source pixels; ``block`` averages
    block x block source pixels into one. TIFF strips are read one at a time
    (only those covering the window), so a large TIFF is never held whole
    (except a tiled or planar one); a non-interlaced 8/16-bit grey or RGB(A)
    PNG is inflated and decoded in strips (rows before the window are decoded
    and dropped); a palette or interlaced PNG and a JPEG are decoded whole.
    ``pixel_scale_arcsec`` is the file's scale; the image's is ``block`` times
    it. ``valid`` is a boolean mask of the whole file (True where there are
    data); a block is valid only when all its pixels are; a path to it is read
    with `read_plane` (non-zero = valid). ``strip_bytes``: filtered bytes of a
    streamed PNG decoded at once (values do not depend on it).
    """
    if isinstance(valid, (str, Path)):
        valid = read_plane(valid)
    path = Path(path)
    if block < 1:
        raise ValueError("block must be >= 1")
    decoded, h, w = _file_size(path)
    r0, c0, r1, c1 = window if window is not None else (0, 0, h, w)
    if not (0 <= r0 < r1 <= h and 0 <= c0 < c1 <= w):
        raise ValueError(f"window {window} outside the image ({h} x {w})")
    n_rows, n_cols = (r1 - r0) // block, (c1 - c0) // block
    if n_rows < 1 or n_cols < 1:
        raise ValueError("window smaller than one block")
    whole_blocks = (r0, c0, r0 + n_rows * block, c0 + n_cols * block)
    rgb, scale = _block_average(path, whole_blocks, block, decoded, strip_bytes)
    block_valid = None if valid is None else _block_valid(valid, (h, w), whole_blocks, block)
    return DisplayImage(
        rgb,
        pixel_scale_arcsec * block,
        block=block,
        origin=(r0, c0),
        valid=block_valid,
        quantum=0.0 if scale == 1.0 else scale / block**2,
    )


# --------------------------------------------------------------------------
# Gate registry
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Measure:
    """One measured value of a gate, before it is judged against a range."""

    id: str  # the result id: the gate id, or "gate:sub"
    value: float | None
    samples: int  # how many stars, tiles, blocks or pixels the value rests on
    min_samples: int  # fewer samples than this: not measured
    detail: str
    worst: tuple[tuple[int, int], ...] = ()  # (row, column) in the source file, worst first
    unit: str = ""
    note: str | None = None  # set when the gate could not measure (reason)


GateFn = Callable[[DisplayImage], Sequence[Measure]]


@dataclass(frozen=True)
class _Entry:
    fn: GateFn
    ids: tuple[str, ...]  # every result id the gate can return


_REGISTRY: dict[str, _Entry] = {}


def register(gate_id: str, ids: Sequence[str] = ()) -> Callable[[GateFn], GateFn]:
    """Register a gate function under ``gate_id``; ``ids`` lists every result id it returns
    (default: the gate id alone)."""

    def decorate(fn: GateFn) -> GateFn:
        if gate_id in _REGISTRY:
            raise ValueError(f"gate {gate_id} registered twice")
        _REGISTRY[gate_id] = _Entry(fn, tuple(ids) or (gate_id,))
        return fn

    return decorate


def registered() -> tuple[str, ...]:
    """The ids of the registered gates, in the order they run."""
    return tuple(_REGISTRY)


def result_ids() -> tuple[str, ...]:
    """Every result id any registered gate can return: the keys a range may be given for."""
    return tuple(i for entry in _REGISTRY.values() for i in entry.ids)


def not_measured(result_id: str, reason: str, samples: int = 0, min_samples: int = 1) -> Measure:
    """A measure that could not be taken, with the reason."""
    return Measure(result_id, None, samples, min_samples, reason, note=reason)


def judge(m: Measure, ranges: Mapping[str, Range]) -> GateResult:
    """The verdict on one measure: a value outside its range is a veto, and a value that
    could not be measured is never a pass."""
    allowed = ranges.get(m.id)
    value = None if m.value is None else float(m.value)
    if m.note is not None:
        return GateResult(m.id, "NOT_MEASURED", value, allowed, m.samples, m.note, m.worst)
    if m.samples < m.min_samples:
        detail = f"{m.samples} samples, fewer than the {m.min_samples} required; {m.detail}"
        return GateResult(m.id, "NOT_MEASURED", value, allowed, m.samples, detail, m.worst)
    if value is None or not math.isfinite(value):
        detail = f"value is not a number; {m.detail}"
        return GateResult(m.id, "NOT_MEASURED", value, allowed, m.samples, detail, m.worst)
    if allowed is None:
        return GateResult(m.id, "NO_RANGE", value, None, m.samples, m.detail, m.worst)
    verdict = "NO_VETO" if allowed.contains(value) else "VETO"
    return GateResult(m.id, verdict, value, allowed, m.samples, m.detail, m.worst)


def measure_all(image: DisplayImage, *, only: Sequence[str] | None = None) -> tuple[Measure, ...]:
    """Every registered gate's measures (or those of the gates named in ``only``), unjudged.

    An image with a non-finite value, and a gate that raises, give `not_measured`
    for every result id of the gate.
    """
    out: list[Measure] = []
    for gate_id, entry in _REGISTRY.items():
        if only is not None and gate_id not in only:
            continue
        if image.nonfinite:
            reason = f"image holds {image.nonfinite} non-finite values"
            out.extend(not_measured(i, reason) for i in entry.ids)
            continue
        try:
            out.extend(entry.fn(image))
        except Exception as exc:  # a broken gate must not read as a pass
            reason = f"gate failed: {type(exc).__name__}: {exc}"
            out.extend(not_measured(i, reason) for i in entry.ids)
    return tuple(out)


def run_gates(
    image: DisplayImage, ranges: Mapping[str, Range], *, only: Sequence[str] | None = None
) -> tuple[GateResult, ...]:
    """Run every registered gate (or those named in ``only``) on ``image`` and judge each
    measure against ``ranges`` (result id -> allowed range)."""
    return tuple(judge(m, ranges) for m in measure_all(image, only=only))


def _bound(x: float | None) -> str:
    return "-" if x is None else f"{x:g}"


def gate_table(results: Sequence[GateResult]) -> list[str]:
    """The results as a Markdown table, one row per measured value."""
    lines = [
        "| gate | verdict | value | allowed | samples | detail |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        value = "n/a" if r.value is None else f"{r.value:.4g}"
        allowed = (
            "" if r.allowed is None else f"{_bound(r.allowed.low)} .. {_bound(r.allowed.high)}"
        )
        detail = r.detail.replace("|", "/")
        if len(detail) > 160:
            detail = detail[:157] + "..."
        lines.append(f"| {r.gate} | {r.verdict} | {value} | {allowed} | {r.samples} | {detail} |")
    return lines
