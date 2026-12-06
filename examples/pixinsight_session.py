"""Run one process in an unattended PixInsight instance and check its result.

A small picture is written as a unit FITS, PixInsight inverts it with PixelMath, and
the saved file is read back and compared with the inversion computed here. It shows
the whole life of a session: build the steps, run them, read what was saved.

Needs a licensed PixInsight and a configuration file (see README, "Configure").
Quit PixInsight first: the session launches its own instance, never touches one you
have open, and waits ten minutes for such an instance to exit before it gives up.

    .venv/bin/python examples/pixinsight_session.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

from astro_rsi.contracts import PiSession
from astro_rsi.pi import load_config, run_session, steps
from astro_rsi.pixels import fit_unit_map, read_unit_fits, to_unit, write_unit_fits


def example_picture(rows: int = 256, columns: int = 384) -> np.ndarray:
    """A smooth ramp with a few bright points, in arbitrary linear units (ADU)."""
    y, x = np.mgrid[0:rows, 0:columns]
    picture = 100.0 + 0.5 * x + 0.25 * y
    for row, column in ((40, 60), (128, 200), (200, 320)):
        picture += 3000.0 * np.exp(-((y - row) ** 2 + (x - column) ** 2) / 8.0)
    return picture.astype(np.float32)


def main() -> int:
    config = load_config()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)

        # PixInsight works in [0, 1]: map the picture's range onto it.
        unit, _ = to_unit(example_picture(), fit_unit_map([example_picture()]))
        source = write_unit_fits(work / "picture.fits", unit, None)

        invert = steps.pixel_math(
            "invert",
            "picture",
            expression="1 - $T",
            symbols="",
            rescale=False,
            truncate=True,
            use_64bit=False,
            new_image=None,
            mask=None,
        )
        session = PiSession(
            opens={"picture": source},
            steps=(invert,),
            saves={"picture": work / "inverted.fits"},
            timeout_seconds=300,
        )

        # Prints one conclusion line; every saved file was read back before "OK".
        result = run_session(session, work / "session", config)
        if result.status != "OK":
            return 1

        inverted = read_unit_fits(result.saved["picture"], flip_rows=False)
        worst = float(np.abs(inverted - (1.0 - unit)).max())
        print(f"largest difference from 1 - picture: {worst:.2e}")
        return 0 if worst < 1e-6 else 1


if __name__ == "__main__":
    sys.exit(main())
