"""The tone curve."""

from __future__ import annotations

import numpy as np
import pytest

from astro_rsi.stretch import FLOOR, apply_stretch, fit_stretch


def test_every_planes_sky_lands_on_the_display_level_and_no_sky_noise_is_clipped():
    stretch = fit_stretch([300.0, 500.0], [5.0, 8.0], [60000.0, 40000.0], sky_display=0.10)
    assert stretch.shadows == (252.0, 452.0)  # each sky less six sigmas of the noisiest plane
    assert stretch.span == 60000.0 - 252.0

    first = np.array([[np.nan, 100.0, 252.0, 270.0, 300.0, 30000.0, 60000.0, 1e9]], np.float32)
    display = apply_stretch(first, stretch.shadows[0], stretch)[0]
    assert display.dtype == np.float32
    assert display[:3] == pytest.approx([FLOOR] * 3)  # no data, below and at the shadows
    assert display[4] == pytest.approx(0.10, abs=1e-6)
    assert display[6] == display[7] == 1.0
    assert (np.diff(display[2:7]) > 0).all()
    second = apply_stretch(np.array([[500.0]], np.float32), stretch.shadows[1], stretch)
    assert second[0, 0] == pytest.approx(0.10, abs=1e-6)

    with pytest.raises(ValueError, match="nothing in the data rises above the sky"):
        fit_stretch([300.0], [5.0], [290.0], sky_display=0.10)
