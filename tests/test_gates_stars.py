"""The gates that read the stars: colour saturation and green cores."""

import numpy as np
from synth_display import add_star, image, sky, star_field

from astro_rsi.contracts import Range
from astro_rsi.gates import run_gates


def results(img, gate, **ranges):
    return {r.gate: r for r in run_gates(img, ranges, only=[gate])}


# ---- star_saturation -------------------------------------------------------


SAT = {"star_saturation:0.20-0.45": Range(0.15, 0.64)}


def coloured_field(chroma: float, n=900, seed=3):
    a = sky(1500, 1500, seed=seed)
    rng = np.random.default_rng(seed + 10)
    for _ in range(n):
        y, x = rng.uniform(40, 1460, 2)
        t = rng.choice([-1.0, 1.0]) * rng.uniform(0.7, 1.0)  # blue or orange
        colour = (1 + chroma * t, 1.0, 1 - chroma * t)
        add_star(a, y, x, float(rng.uniform(0.2, 0.45)), colour=colour)
    return image(a)


def test_star_saturation_vetoes_grey_and_overcoloured_stars():
    ok = results(coloured_field(0.3), "star_saturation", **SAT)["star_saturation:0.20-0.45"]
    assert ok.verdict == "NO_VETO" and ok.samples >= 20
    grey = results(coloured_field(0.02), "star_saturation", **SAT)["star_saturation:0.20-0.45"]
    assert grey.verdict == "VETO" and grey.value < 0.15
    loud = results(coloured_field(0.95), "star_saturation", **SAT)["star_saturation:0.20-0.45"]
    assert loud.verdict == "VETO" and loud.value > 0.64
    none = results(image(sky(800, 800)), "star_saturation", **SAT)["star_saturation:0.20-0.45"]
    assert none.verdict == "NOT_MEASURED"


# ---- green_stars -----------------------------------------------------------


def test_green_stars_vetoes_green_cores_not_coloured_fringes():
    rg = {"green_stars": Range(None, 0.05)}
    a = sky(1200, 1200)
    star_field(a, 400, colour=(1.0, 0.95, 0.9))
    ok = results(image(a), "green_stars", **rg)["green_stars"]
    assert ok.verdict == "NO_VETO" and ok.value < 0.05
    b = sky(1200, 1200)
    star_field(b, 400, colour=(0.9, 1.0, 0.9))
    bad = results(image(b), "green_stars", **rg)["green_stars"]
    assert bad.verdict == "VETO" and bad.value > 0.5 and bad.worst
    none = results(image(sky(600, 600)), "green_stars", **rg)["green_stars"]
    assert none.verdict == "NOT_MEASURED"
    # large white stars with a magenta fringe in the 4-8 px ring: their ring is not their background
    c = sky(1200, 1200)
    star_field(c, 400, colour=(1.0, 0.95, 0.9))
    for k in range(60):
        y, x = 100 + 140 * (k // 8), 110 + 140 * (k % 8)
        add_star(c, y, x, 0.3, sigma=5.0, colour=(1.0, 0.8, 1.0))
        add_star(c, y, x, -0.3, sigma=2.5, colour=(1.0, 0.8, 1.0))
        add_star(c, y, x, 0.4, sigma=1.6)
    big = results(image(c), "green_stars", **rg)["green_stars"]
    assert big.verdict == "NO_VETO" and big.value < 0.05, big.detail
    # at half the pixel scale stars span twice the pixels: the core and ring follow
    d = sky(2400, 2400)
    for y, x, p in star_field(sky(1200, 1200), 400, colour=(0.9, 1.0, 0.9)):
        add_star(d, 2 * y, 2 * x, p, sigma=3.2, colour=(0.9, 1.0, 0.9))
    fine = results(image(d, scale=0.324), "green_stars", **rg)["green_stars"]
    assert fine.verdict == "VETO" and fine.value > 0.5
