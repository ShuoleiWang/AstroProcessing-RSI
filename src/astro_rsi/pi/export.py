"""A display file from a session: a 16-bit TIFF with an embedded ICC profile, written by
PixInsight (`save_tiff16`) and proven by reading it back in Python (`verify_tiff16`)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tifffile

from ..contracts import PiStep

ICC_TAG = 34675

_BODY = """
var path = %(path)s, profile = %(profile)s;
var tmp = path.replace(/\\.tiff?$/i, "") + ".astro-rsi-partial.tif";
if (File.exists(path)) throw new Error("refusing to overwrite " + path);
if (File.exists(tmp)) throw new Error("temporary file exists: " + tmp);
if (!File.exists(profile)) throw new Error("ICC profile missing: " + profile);
var img = ctx.view(%(view)s).image;
var F = new FileFormat("TIFF", false, true), f = new FileFormatInstance(F);
try {
   if (f.isNull || !f.create(tmp, "")) throw new Error("cannot create " + tmp);
   var d = new ImageDescription; d.bitsPerSample = 16; d.ieeefpSampleFormat = false;
   if (!f.setOptions(d)) throw new Error("TIFF options refused");
   f.iccProfile = File.readFile(profile);
   var ok = f.writeImage(img);
   f.close();
   if (!ok || !File.exists(tmp)) throw new Error("writing " + tmp + " failed");
   File.move(tmp, path);
} catch (x) {
   // tmp did not exist before, so it is this step's own; left behind it blocks every later run
   if (File.exists(tmp)) File.remove(tmp);
   throw x;
}
return { path: path, width: img.width, height: img.height, channels: img.numberOfChannels };
"""


def save_tiff16(step_id: str, view_id: str, *, path: Path, icc_profile: Path) -> PiStep:
    """A script step that writes ``view_id`` as a 16-bit integer TIFF to the new file
    ``path`` (create-only, through a temporary name) with the bytes of the ICC profile file
    ``icc_profile`` embedded. The pixels are not changed: assign or convert to that profile
    first.

    The file is not one of the session's saves: the runner neither refuses an existing
    ``path`` before launch (the step itself refuses it when it runs) nor reads the TIFF back.
    A session that ends OK proves nothing about it; the caller must check it with
    ``verify_tiff16``."""
    for p, what in ((path, "path"), (icc_profile, "icc_profile")):
        if not Path(p).is_absolute():
            raise ValueError(f"save_tiff16: {what} must be absolute: {p}")
    if Path(path).suffix.lower() not in (".tif", ".tiff"):
        raise ValueError("save_tiff16: path must end in .tif or .tiff")
    body = _BODY % {
        "path": json.dumps(str(path)),
        "profile": json.dumps(str(icc_profile)),
        "view": json.dumps(view_id),
    }
    return PiStep(step_id, "script", {}, None, script=body)


@dataclass(frozen=True)
class TiffCheck:
    """The verdict of `verify_tiff16`: whether the file passed, and what was found."""

    ok: bool
    detail: str


def verify_tiff16(
    path: Path,
    *,
    shape: tuple[int, ...],
    expected: np.ndarray | None,
    icc_marker: bytes,
) -> TiffCheck:
    """Read the TIFF back: uint16, ``shape`` (H, W) or (H, W, 3), an embedded ICC profile
    containing ``icc_marker`` (e.g. b"sRGB"), and, with ``expected`` (unit floats of the
    same shape), every sample within one step of round(expected * 65535)."""
    path = Path(path)
    if not path.is_file():
        return TiffCheck(False, f"{path.name} missing")
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        data = page.asarray()
        tag = page.tags.get(ICC_TAG)
        icc = bytes(tag.value) if tag is not None else b""
    if data.dtype != np.uint16:
        return TiffCheck(False, f"{path.name} is {data.dtype}, expected uint16")
    if data.shape != tuple(shape):
        return TiffCheck(False, f"{path.name} shape {data.shape}, expected {tuple(shape)}")
    if not icc:
        return TiffCheck(False, f"{path.name} has no embedded ICC profile")
    if icc_marker not in icc:
        return TiffCheck(
            False, f"{path.name}: the embedded profile does not contain {icc_marker!r}"
        )
    if expected is not None:
        want = np.rint(np.clip(np.asarray(expected, np.float64), 0, 1) * 65535.0)
        worst = float(np.abs(data.astype(np.float64) - want).max())
        if worst > 1.0:
            return TiffCheck(
                False, f"{path.name} differs from the expected pixels by {worst:.0f} steps"
            )
    return TiffCheck(True, f"{path.name}: uint16 {data.shape}, ICC profile {len(icc)} bytes")
