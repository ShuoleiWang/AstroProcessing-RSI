"""The gates that read the sky: level, clipping at both ends, neutrality and mottle."""

import numpy as np
from scipy import ndimage as nd
from synth_display import add_star, image, sky, star_field

from astro_rsi.contracts import Range
from astro_rsi.gates import DisplayImage, run_gates
from astro_rsi.gates._common import find_stars, near_invalid


def one(img, gid, **ranges):
    res = {r.gate: r for r in run_gates(img, ranges, only=[gid.split(":")[0]])}
    return res[gid]


# ---- sky_level -------------------------------------------------------------


def galaxy_frame(sky_level: float):
    """A frame two-thirds filled by a bright smooth object: a global median would read the
    object."""
    a = sky(900, 1200, level=sky_level)
    yy, xx = np.mgrid[:900, :1200]
    rho2 = ((yy - 450) / 400.0) ** 2 + ((xx - 600) / 520.0) ** 2
    a += (0.25 * np.exp(-(rho2**3)))[..., None].astype(np.float32)
    star_field(a, 300)
    return image(a)


def test_sky_level_reads_the_sky_not_the_object():
    img = galaxy_frame(0.095)
    assert float(np.median(img.luminance)) > 0.15  # the trap
    r = one(img, "sky_level", sky_level=Range(0.09, 0.10))
    assert r.verdict == "NO_VETO" and abs(r.value - 0.095) < 0.004 and r.worst


def test_sky_level_vetoes_a_bright_sky():
    r = one(galaxy_frame(0.15), "sky_level", sky_level=Range(0.09, 0.10))
    assert r.verdict == "VETO" and r.value > 0.14


def test_sky_level_is_not_measured_on_a_tiny_image():
    r = one(image(sky(60, 60)), "sky_level", sky_level=Range(0.09, 0.10))
    assert r.verdict == "NOT_MEASURED"


def test_dark_gap_vetoes_deep_cirrus_gaps():
    rng = np.random.default_rng(5)
    a = sky(1800, 1800, level=0.12)
    clouds = nd.gaussian_filter(rng.normal(0, 1, (1800, 1800)), 40)
    clouds = (clouds / clouds.std()).astype(np.float32)
    gentle = a + 0.012 * clouds[..., None]
    harsh = a + 0.045 * clouds[..., None]
    rg = Range(0.60, 0.86)
    assert (
        one(image(gentle), "sky_level:dark_gap", **{"sky_level:dark_gap": rg}).verdict == "NO_VETO"
    )
    bad = one(image(harsh), "sky_level:dark_gap", **{"sky_level:dark_gap": rg})
    assert bad.verdict == "VETO" and bad.value < 0.60 and bad.worst
    assert (
        one(image(sky(100, 100)), "sky_level:dark_gap", **{"sky_level:dark_gap": rg}).verdict
        == "NOT_MEASURED"
    )


def test_dark_patch_finds_a_patch_at_the_frame_edge():
    """A background model subtracted too deep at the frame's edge leaves sky darker than its
    surroundings."""
    a = sky(1800, 1800, level=0.11, seed=3)
    star_field(a, 400, seed=4)
    clean = one(image(a), "sky_level:dark_patch")
    sigma = float(np.std(image(a).luminance[:300, 900:1200]))
    yy, xx = np.mgrid[:1800, :1800]
    patch = np.exp(
        -((((yy - 800) / 180.0) ** 2 + (xx / 120.0) ** 2) ** 2)
    )  # rows ~600-1000, columns < ~150
    b = a - (1.8 * sigma * patch)[..., None].astype(np.float32)
    bad = one(image(b), "sky_level:dark_patch")
    assert clean.value is not None and clean.value < 0.5, clean.detail  # reported, not judged
    assert bad.value > 1.2 and bad.worst[0][1] < 200 and 600 < bad.worst[0][0] < 1000, bad.detail
    # at the edge, in units of the sky's own texture: a hole in a smooth sky vetoes; the same
    # hole in open sky is not an edge patch; on a sky with cirrus-like texture of the same depth
    # it is one gap among others
    rule = {"sky_level:dark_patch@edge": Range(None, 2.8)}
    edge = one(image(b), "sky_level:dark_patch@edge", **rule)
    assert edge.verdict == "VETO" and edge.worst[0][1] < 200, edge.detail
    inner = a - (1.8 * sigma * np.roll(patch, 900, axis=1))[..., None].astype(np.float32)
    assert one(image(inner), "sky_level:dark_patch@edge", **rule).value == 0.0
    texture = nd.gaussian_filter(np.random.default_rng(5).standard_normal((1800, 1800)), 60)
    cirrus = b + (2.0 * sigma * texture / texture.std())[..., None].astype(np.float32)
    assert one(image(cirrus), "sky_level:dark_patch@edge", **rule).verdict == "NO_VETO"


# ---- black_clip ------------------------------------------------------------


def test_black_clip_vetoes_a_crushed_patch_and_a_low_darkest_level():
    a = sky(400, 400, level=0.1)
    ok = one(image(a), "black_clip", black_clip=Range(None, 0.0))
    assert ok.verdict == "NO_VETO" and ok.value == 0.0
    b = a.copy()
    b[100:120, 200:230, 2] = 0.0  # one channel crushed in a patch
    bad = one(image(b), "black_clip", black_clip=Range(None, 0.0))
    assert (
        bad.verdict == "VETO"
        and bad.worst
        and abs(bad.worst[0][0] - 110) < 40
        and abs(bad.worst[0][1] - 215) < 40
    )
    c = a.copy()
    c[100:120, 200:230] = 0.03  # a crushed but not zero patch: darker than the darkest 0.1 % allows
    p = one(image(c), "black_clip:p0.1", **{"black_clip:p0.1": Range(0.058, 0.125)})
    assert p.verdict == "VETO" and p.value < 0.058
    assert (
        one(image(a), "black_clip:p0.1", **{"black_clip:p0.1": Range(0.058, 0.125)}).verdict
        == "NO_VETO"
    )
    assert (
        one(image(sky(50, 50)), "black_clip", black_clip=Range(None, 0.0)).verdict == "NOT_MEASURED"
    )


# ---- white_clip ------------------------------------------------------------


def test_white_clip_counts_only_non_star_regions():
    a = sky(600, 600)
    for y, x in ((100, 100), (300, 450), (500, 200)):
        add_star(a, y, x, 3.0, sigma=3.0)  # clipped round star cores
    ok = one(image(a), "white_clip", white_clip=Range(None, 0.0))
    assert ok.verdict == "NO_VETO" and ok.value == 0.0
    b = a.copy()
    b[200:330, 150:420] = 1.0  # a burnt galaxy core
    bad = one(image(b), "white_clip", white_clip=Range(None, 0.0))
    assert bad.verdict == "VETO" and bad.worst and abs(bad.worst[0][0] - 265) < 5
    assert (
        one(image(sky(60, 60)), "white_clip", white_clip=Range(None, 0.0)).verdict == "NOT_MEASURED"
    )


# ---- sky_neutrality --------------------------------------------------------


def test_sky_neutrality_cast_and_gradient():
    rg = {"sky_neutrality": Range(None, 0.02), "sky_neutrality:tiles": Range(None, 0.02)}
    a = sky(1200, 1500)
    star_field(a, 300)
    ok = {r.gate: r for r in run_gates(image(a), rg, only=["sky_neutrality"])}
    assert (
        ok["sky_neutrality"].verdict == "NO_VETO"
        and ok["sky_neutrality:tiles"].verdict == "NO_VETO"
    )
    cast = sky(1200, 1500, colour=(0.95, 1.08, 0.97))
    r = one(image(cast), "sky_neutrality", **rg)
    assert r.verdict == "VETO" and r.value > 0.05
    grad = a.copy()
    yy, xx = np.mgrid[:1200, :1500]
    w = np.clip((xx - 900) / 600.0, 0, 1) * np.clip((yy - 700) / 500.0, 0, 1)
    grad[..., 1] += (0.03 * w).astype(np.float32)  # green creeping into one corner
    g = {r.gate: r for r in run_gates(image(grad), rg, only=["sky_neutrality"])}
    assert g["sky_neutrality:tiles"].verdict == "VETO"
    assert (
        g["sky_neutrality:tiles"].worst[0][0] > 800 and g["sky_neutrality:tiles"].worst[0][1] > 1000
    )
    small = {r.gate: r for r in run_gates(image(sky(120, 120)), rg, only=["sky_neutrality"])}
    assert small["sky_neutrality:tiles"].verdict == "NOT_MEASURED"
    # green: a cast too small for the cast range, but green; cyan and yellow casts are not green
    rg = {"sky_neutrality": Range(None, 0.05), "sky_neutrality:green": Range(None, 0.02)}
    green = {
        r.gate: r
        for r in run_gates(
            image(sky(1200, 1500, colour=(0.985, 1.03, 0.985))), rg, only=["sky_neutrality"]
        )
    }
    assert (
        green["sky_neutrality"].verdict == "NO_VETO"
        and green["sky_neutrality:green"].verdict == "VETO"
    )
    assert abs(green["sky_neutrality:green"].value - 0.045) < 0.005
    for colour in ((0.94, 1.03, 1.03), (1.03, 1.03, 0.94)):
        assert (
            one(image(sky(1200, 1500, colour=colour)), "sky_neutrality:green", **rg).value < 0.005
        )


# ---- sky_mottle ------------------------------------------------------------


def test_sky_mottle_vetoes_blotches_of_its_band_size():
    rg = {"sky_mottle:5.2-10.4": Range(None, 4.2)}
    a = sky(1500, 1500, level=0.12, noise=0.002)
    ok = one(image(a), "sky_mottle:5.2-10.4", **rg)
    assert ok.verdict == "NO_VETO" and ok.samples >= 8
    rng = np.random.default_rng(9)
    blot = nd.gaussian_filter(rng.normal(0, 1, (1500, 1500)), 8.0 / 0.648 * 1.2)
    blot = (blot / blot.std()).astype(np.float32)
    b = a + 0.03 * blot[..., None]  # blotches of about 10 arcsec
    bad = one(image(b), "sky_mottle:5.2-10.4", **rg)
    assert bad.verdict == "VETO" and bad.value > 4.2 and bad.worst
    assert one(image(sky(100, 100)), "sky_mottle:5.2-10.4", **rg).verdict == "NOT_MEASURED"
    coarse = one(
        image(sky(400, 400), scale=2.0),
        "sky_mottle:0.65-1.3",
        **{"sky_mottle:0.65-1.3": Range(None, 9)},
    )
    assert coarse.verdict == "NOT_MEASURED" and "finer than half a pixel" in coarse.detail


def test_black_clip_border_without_and_with_a_valid_mask():
    a = np.clip(sky(400, 400, level=0.1), 0, 1)
    a[:, :50] = 0.0  # a mosaic border without data
    r = one(DisplayImage(a, 0.648), "black_clip", black_clip=Range(None, 0.0))
    assert r.verdict == "VETO" and "possible no-data border: 20000 pixels" in r.detail
    valid = np.ones((400, 400), bool)
    valid[:, :50] = False
    m = one(DisplayImage(a, 0.648, valid=valid), "black_clip", black_clip=Range(None, 0.0))
    assert (
        m.verdict == "NO_VETO"
        and m.value == 0.0
        and m.samples == 350 * 400
        and "border" not in m.detail
    )
    a = a.copy()
    a[200:206, 200:205, 1] = 0.0  # a crushed area with data still counts
    m = one(DisplayImage(a, 0.648, valid=valid), "black_clip", black_clip=Range(None, 0.0))
    assert m.verdict == "VETO"
    # the border is still in the picture, at 0 or lifted to the 16-bit floor; the crushed area
    # inside is not
    a = a.copy()
    a[:, :50] = np.float32(1.0 / 65535.0)
    e = one(DisplayImage(a, 0.648, valid=valid), "empty_frame", empty_frame=Range(None, 0.001))
    assert e.verdict == "VETO" and e.value == 50 * 400 / 400**2 and e.worst[0][1] < 50
    a = a.copy()
    a[:, :50] = 0.1
    assert one(DisplayImage(a, 0.648), "empty_frame", empty_frame=Range(None, 0.001)).value == 0.0


def test_black_clip_counts_areas_not_outlier_pixels():
    a = sky(1300, 900, level=0.1)
    rng = np.random.default_rng(11)
    cell = rng.choice(60 * 40, 300, replace=False)  # 300 of a grid 20 px apart: never touching
    a[60 + 20 * (cell // 40), 50 + 20 * (cell % 40), rng.integers(0, 3, 300)] = (
        0.0  # single-channel outliers
    )
    a[1250, 300:307, 0] = 0.0  # a 7 px group
    rule = {"black_clip": Range(None, 0.0)}
    ok = one(image(a), "black_clip", **rule)
    iso = one(image(a), "black_clip:isolated")
    assert ok.verdict == "NO_VETO" and ok.value == 0.0
    assert (
        iso.value == 307 and "301 groups, the largest 7 px" in iso.detail and len(iso.worst) == 12
    )
    assert iso.worst[0] == (1250, 303)
    n_floor = 307
    b = a.copy()
    b[505:520, 600:602, 2] = 0.0  # 30 px in one channel, across the row-512 strip boundary
    bad = one(image(b), "black_clip", **rule)
    assert bad.verdict == "VETO" and bad.value == 30 / (1300 * 900)
    assert (
        one(image(b), "black_clip:isolated").value == n_floor
    )  # the group is not isolated, and counted once
    c = a.copy()
    c[700, 300:309, 0] = c[700, 309:318, 1] = c[700, 318:327, 2] = (
        0.0  # 9 px per channel, side by side
    )
    assert (
        one(image(c), "black_clip").value == 0.0
    )  # groups are taken per channel, not on their union
    assert one(image(c), "black_clip:isolated").value == n_floor + 27


def test_valid_mask_keeps_sky_and_stars_off_the_border():
    a = sky(900, 1200, level=0.1)
    star_field(a, 400)
    a = np.clip(a, 0, 1)
    a[:, :400] = 0.0  # a third of the frame without data
    valid = np.ones(a.shape[:2], bool)
    valid[:, :400] = False
    blind = one(DisplayImage(a, 0.648), "sky_level", sky_level=Range(0.09, 0.11))
    assert blind.verdict == "VETO"  # the empty border reads as the darkest sky
    seen = one(DisplayImage(a, 0.648, valid=valid), "sky_level", sky_level=Range(0.09, 0.11))
    assert seen.verdict == "NO_VETO" and abs(seen.value - 0.1) < 0.003
    im = DisplayImage(a, 0.648, valid=valid)
    st = find_stars(im)
    near = near_invalid(im)
    assert len(st.x) > 100 and not near[st.y.round().astype(int), st.x.round().astype(int)].any()
    # a no-data column 1 px wide is not an area of 20 x 20 px: it gets no margin; a 20 x 20
    # square does
    line = np.ones(a.shape[:2], bool)
    line[200:700, 800] = False
    assert near_invalid(DisplayImage(a, 0.648, valid=line)) is None
    square = line.copy()
    square[100:120, 1000:1020] = False
    near = near_invalid(DisplayImage(a, 0.648, valid=square))
    assert near is not None and near[110, 1035] and not near[450, 830]
