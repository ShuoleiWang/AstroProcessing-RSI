---
name: star-rendering
description: Render the stars of a deep-sky astrophoto so that they look natural. Covers cores, glows, diffraction spikes, colour, size and dense star fields. Use when stars look fake, too small, ringed, flat-topped, hard-edged, grey, green or over-coloured, when a bright star's halo looks wrong, before changing a BlurXTerminator star setting or a star stretch, and before delivering any picture with bright stars.
---

# Star rendering

Stars are where a viewer first sees that a picture was over-processed, and where
jurors look first.

## What a natural star is

- A white-hot centre that grows with the star's brightness, not the same soft blob for
  every star.
- The star's own colour from the rim of the centre outward through the glow.
- A round glow whose size grows with brightness, under one rule for every star.
- Diffraction spikes in their own alternating colours: along each arm red, green and
  blue alternate, because diffraction scales with wavelength. Grey spikes are wrong.
- A natural spread of brightness: many faint stars, few bright ones, never a field of
  equal dots.

## Build stars from the root

When a star looks wrong, look at the sharpening and the stretch before adding a display
rule. Patches on the display (white fills, colour fills, shoulders on the curve) were
rejected one after another; the chain below replaced them and was accepted.

1. Star image from a **BlurXTerminator correct-only** run: no star sharpening.
2. Star-free image with StarXTerminator; the star layer is the image minus the
   star-free image. No star list, no star model, no rule per star.
3. Each channel through **one rational curve** `L / (L + LH)`, the standard stretch in
   star flux, then screened onto the picture. `LH` (in the image's linear units) sets
   how strongly faint stars show; halving it roughly doubles the star field.
4. The white centre comes from the curve: a gradual white share `M / (M + LW)` of the
   strongest channel, with `LW` well above `LH`. Never from a boost or a fill.

To check a star against a reference picture, compare peak against flux and the profile
of the brightest stars on the same grid.

## Never

| Do not | What it produces |
|---|---|
| Boost bright stars or clip their cores | a flat white plate with a step at its rim |
| Fill a saturated core with white or with colour | a plate, or a disc of saturated colour |
| Keep the stack's colour to the centre of a bright star | blue-violet discs that read as fake |
| Apply a per-pixel "no star is green" limit, a green-removal tool or desaturation to the star layer | grey stars, and spikes that lose their green runs |
| Dim spikes through a spike mask | a dark ring round the core |
| Threshold the star layer, or gate faint light out of it | hard edges; faint stars smeared away |
| Remove a bright star's glow completely | a point without a glow reads as fake |
| Draw, place or scatter stars | see `image-fidelity` |

## Size

- BlurXTerminator's star sharpening shrinks every field star. Measured on one mosaic:
  at 0.25 stars came out at about 0.59 of their width in the stack, at 0.16 at 0.65,
  at 0.08 at 0.71, and at 0.00 at 0.77.
- Jurors marked the 0.25 stars as "overly reduced": small hard-edged discs with a
  coloured rim. For a juried picture keep stars near their size in the stack.
- Judge a size change on the displayed picture: the diameter at half the displayed
  peak. The stretch makes every star a disc set by its wings, so a 28 % gain in linear
  width was a 17 % gain on the display. State the ceiling (the stack's own star through
  the same curve) before starting.
- Judge star proportions on the whole frame, not on crops.

## Glows and halos

- Every bright star keeps its own glow. Bigger glows for brighter stars, ranked by
  catalogue magnitude (cores are saturated, so the stack's own peak cannot rank them).
- Find where a large halo comes from before touching it: per-frame annulus photometry
  divided by the frame's transparency. A halo that is the same in every clear frame is
  the optics; one that varies belongs to frame selection.
- A model that removes a star's halo also removes the sky under it. The result is a
  clean dark disc with the faint background stopping on a circle.
- A round subtraction of a glow that is not round digs pockets. Measure by direction,
  and never go below the level far from the star.
- A disc, ring or edge round a star in your own crops is compared with the unprocessed
  stack (ring profile, spike against surroundings) before it is called optics. If the
  stack does not have it, the processing made it, and it blocks delivery.
- In a star-free broadband layer, scattered light forms discs of 500 px and more round
  the brightest stars and looks like clouds. Before showing any diffuse layer, take
  ring-median profiles out to at least 700 px and judge them against the same statistic
  at random centres; look at views wider than the disc.

## Rings and pits

- A dark ring round a star is a veto. Check isolated stars, small stars inside a bright
  star's glow, and stars on bright nebula; a check of isolated stars alone missed the
  rings a jury then marked.
- Trace a suspected ring through the linear stages (stack, deconvolved, final) before
  calling it a processing ring: the valley between two spikes and nebula structure are
  in the stack.
- After any change to how star positions are filled in a star-free layer, rerun the pit
  check at the star positions.
- A check must reach beyond the range of the rule it checks. A rule that ended at 64 px
  passed a check that stopped at 57 px.

## Colour

- Star colour comes from the calibrated, unsharpened image: over about 3 px round the
  star, not at the peak pixel (the channel with the narrowest star image wins there),
  and from the light above the local background, or the gaps between stars are tinted.
- Sharpening an RGB image gathers the green of faint stars more than their red and
  blue. Print green over the mean of red and blue by brightness class for the
  unsharpened calibrated image and for the render: they must agree.
- A green cast on blue and near-white stars: calibrate green on the stars' own colour
  sequence (green against the mean of red and blue, as a function of `ln(B / R)`).
  Clamping green to the larger of red and blue only pins those stars at cyan.
- No star is bluer than a saturation of about 0.38 (the black-body limit, hue near
  220 degrees). A white reference taken on a reddened field exaggerates the blue side.
- Leave the spike arms of bright stars out of every green or colour correction, and
  prove pixel by pixel that the arms kept their strongest channel.
- Before handing over, print the share of faint star peaks whose strongest channel is
  green, and look at a 4 x zoom.

## Dense star fields

- Try the stretch first. "Packed with stars" comes mostly from a brighter stretch that
  lifts the fine texture already there.
- Count before looking for more stars: local maxima per square arcminute, and the share
  already visible. If most are shown, the field is at its resolution limit. Compare
  variants at equal star size: more peaks from smaller stars is not more density.
- At the resolution limit no deconvolution, catalogue or lifting trick adds real stars;
  sharper data does.
- Keep the grain. No noise reduction that costs star visibility.
- A strongly compressing curve makes equal dots, and a cluster no longer stands out.
- On deep fields StarXTerminator also removes compact galaxies and lensed arcs
  (94 to 102 % of their flux, measured). Check compact non-stellar sources before and
  after, or build the star layer from catalogued stars only.

## Checks

- `astro-rsi gates`: `star_saturation` by brightness class, `green_stars`, `white_clip`.
- The steepest one-pixel fall of a bright star's display profile: 0.16 of the display
  range read as a cliff; the accepted star curve gives 0.08 to 0.10.
- Contact sheets of the brightest stars at 100 % and at 3 to 8 x, plus a second sample
  drawn another way, before delivery.
