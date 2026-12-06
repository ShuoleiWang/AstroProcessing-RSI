"""The texture gate: a pasted or over-smoothed patch is found, natural smooth areas are not."""

import numpy as np
from synth_display import add_bright_star, image, star_field

from astro_rsi.contracts import Range
from astro_rsi.gates import run_gates

FLAT = {"texture:flat_patch": Range(None, 200.0)}


def flat_patch(a):
    return {r.gate: r for r in run_gates(image(a), FLAT, only=["texture"])}["texture:flat_patch"]


def scene(n=1200):
    """Sky with stars, two bright stars with white cores, a bright smooth galaxy, and a region
    denoised more towards its centre (noise 0.02 of the sky's there, full 300 px out)."""
    rng = np.random.default_rng(11)
    level = 0.11
    yy, xx = np.mgrid[:n, :n]
    r = np.hypot(yy - 800, xx - 400)
    f = np.clip(0.02 + 0.98 * (r / 300.0) ** 2, 0.02, 1.0)
    a = (level + rng.normal(0.0, 0.003, (n, n, 3)) * f[..., None]).astype(np.float32)
    star_field(a, 300, seed=12)
    add_bright_star(a, 300, 300, core=7, amp32=0.1, slope=-1.7, reach=500)
    add_bright_star(a, 900, 950, core=7, amp32=0.1, slope=-1.7, reach=500)
    g = np.hypot((yy - 300) / 60.0, (xx - 900) / 30.0)
    # a bright smooth galaxy, as noisy as the sky under it
    a += (0.3 * np.exp(-(g**2)))[..., None].astype(np.float32)
    return a


def test_flat_patch_finds_a_pasted_disc_not_fading_regions_cores_or_galaxies():
    a = scene()
    clean = flat_patch(a)
    assert clean.verdict == "NO_VETO" and clean.value == 0.0, clean.detail
    yy, xx = np.mgrid[:1200, :1200]
    disc = np.hypot(yy - 600, xx - 1000) < 40
    a[disc] = 0.11  # continued sky without noise
    bad = flat_patch(a)
    assert bad.verdict == "VETO" and 3000 < bad.value < 5100, bad.detail
    assert abs(bad.worst[0][0] - 600) < 5 and abs(bad.worst[0][1] - 1000) < 5
