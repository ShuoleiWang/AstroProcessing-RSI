---
name: star-rendering
description: Render the stars of a deep-sky astrophoto so that they look natural. Covers cores, glows and their shape, the wide haze of scattered light round bright stars, diffraction spikes, colour, size and dense star fields. Use when stars look fake, too small, ringed, flat-topped, hard-edged, rhombic, grey, green or over-coloured, when a bright star's halo looks wrong or too wide, before changing a BlurXTerminator star setting, a star stretch or a glow, and before delivering any picture with bright stars.
---

# Star rendering

Stars are where a viewer first sees that a picture was over-processed, and where
jurors look first.

## What a natural star is

- A white-hot centre that grows with the star's brightness, not the same soft blob for
  every star.
- The star's own colour, one colour, from the rim of the centre to the end of the glow.
- A round glow whose size grows with brightness, under one rule for every star, and
  whose profile falls smoothly: no ring, no step, no edge.
- Diffraction spikes in their own alternating colours: along each arm red, green and
  blue alternate, because diffraction scales with wavelength. Grey spikes are wrong.
- A natural spread of brightness: many faint stars, few bright ones, never a field of
  equal dots.

## Look at the untouched stars first

- Before any star step, put the master whose stars nothing has touched through the
  final tone curve and look. What read as fake round a star was nearly always added by
  processing: a glow that is in the data looks natural.
- Change a star only for what that render shows as wrong: a glow far outside what
  reference stars of the same magnitude show at the same angular scale, or the wide
  haze described below. Compare whole radial profiles, not three radii.
- Show the first version as three views side by side: untouched, processed, and a
  reference star of the same magnitude. Do not repair for several rounds first.
- When the same star needs a second patch, stop and go back to the untouched render.

## Build stars from the root

When a star looks wrong, look at the sharpening and the stretch before adding a display
rule. Patches on the display (white fills, colour fills, shoulders on the star curve)
were rejected one after another; the chain below replaced them and was accepted on
nebula fields. In deep galaxy fields a star-removal tool also takes compact galaxies
(see "Dense star fields"): there the stars stay in the picture, or the star layer is
gated on a catalogue.

1. Star image from a **BlurXTerminator correct-only** run: no star sharpening.
2. Star-free image with StarXTerminator; the star layer is the image minus the
   star-free image. No star list, no star model, no rule per star.
3. Each channel through **one rational curve** `L / (L + LH)`, the standard stretch in
   star flux, then screened onto the picture. `LH` (in the image's linear units) sets
   how strongly faint stars show; halving it roughly doubles the star field.
4. The white centre comes from the curve: a gradual white share `M / (M + LW)` of the
   strongest channel, with `LW` well above `LH`. Never from a boost or a fill.

A hard-edged white plate at the core means the curve reaches white too early. On one
accepted picture a highlight shoulder on the picture's one global curve, which moved the
white point about five times higher in linear units, made the transition smooth; the
star sharpening did not have to change.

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
| Process the spikes as their own layer | spikes that start away from the core, wide and dim |
| Subtract a model of the glow channel by channel | colour rings and steps (each channel's model flux is off by 15 to 20 %) |
| Clip the glow above a fitted power law, with or without smoothing | a hard-edged disc |
| Subtract ring medians as "the glow" out to large radii | the sky and the cirrus go with it: a dark disc hundreds of pixels wide |
| Reshape a glow pixel by pixel after deconvolution | coloured rays |
| Measure or correct a faint star that sits beside a bright one | what is measured is the neighbour's glow: a dark ring is dug |
| Threshold the star layer, or gate faint light out of it | hard edges; faint stars smeared away |
| Remove a bright star's glow completely | a point without a glow reads as fake |
| Raise starlight pixel by pixel | the feet of the spikes are lifted with it: rhombic glows, speckled rims |
| Raise starlight with a gain that saturates | coloured discs with an edge |
| Give a star one colour share at every radius, centre included | stars like stickers, and a flat saturated collar round bright blue ones, where the blue channel is full |
| Lay colour from an unsharpened image under a sharpened brightness | the colour reaches further out than the light: a dark blue rim round very blue stars on a warm ground |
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

### How much of the frame the glows cover

Judge glow size over the whole frame as well as star by star. In a field with many
bright stars, glows that were ordinary one by one covered 3.5 % of the frame (counted
where they stand more than 0.05 of the display range above their surroundings) and were
too large for the author. At 1.9 % they were accepted; at 1.1 % they had been too small.

### Changing a glow

Every accepted change of a glow had the same form: the star's own measured ring profile
times one smooth gain.

- **The same gain in every channel.** The colour ratio is kept, so no colour ring
  appears.
- **A smooth gain without a knee.** A gain shaped like a Lorentzian left a ball of
  light with an edge at 30 to 60 px. A gain that keeps falling as a power of the radius
  did not.
- **A smooth profile.** Smooth the measured ring profile first (a local quadratic in
  the logarithm of the profile). A stepped profile removes a plateau, which shows as a
  faint dark ring inside the glow.
- **A smooth end.** The amount removed must reach nothing by itself. A correction cut
  off at an outer radius left a faint circle, darker inside than outside. Check by
  quadrant against the untouched data to well beyond the reach of the correction: an
  average over all directions hides the edge.

### The wide haze of scattered light

A render from masters whose stars were never touched keeps the measured star colours
and the natural growth of the glow with brightness. On a fast reflector it can also show
the telescope's scattered light: a coloured haze that reaches 2 to 4 arcmin round the
brightest stars. On one instrument the aureole fell as r^-1.3 beyond 45 arcsec, far
more slowly than the glows of stars of the same magnitude in juried reference pictures.

The accepted reduction is one smooth gain by angular distance, the same for every star,
on each star's round light:

- The picture gets one round, smooth term per star:
  `display + [G(sum of g x p) - T(sum of p)]`. `p` is a star's ring profile between the
  spikes, smoothed in the logarithm of the radius and never rising; `g` is the shared
  gain; `T` is the picture's tone curve and `G` the curve used for starlight.
- Spikes, grain, neighbouring stars and galaxies stay the picture's own pixels. A
  pixel's colour relative to its light above the sky is kept.
- Never per star, and never for the brightest stars only: that breaks the one rule by
  which glows grow with brightness.
- Never by darkening the tone curve. That steepens the edge of every glow, which was
  rejected as an edge that changes too fast.
- Measure the profiles of all stars down to about magnitude 10.5, out to 700 arcsec, in
  passes, each with the other stars taken off. Include bright stars outside the frame.
- Follow each profile down to about 0.004 of the display range before a power law
  continues it, so that the correction ends in nothing. Continuing from 0.02 dug dark
  patches beside the bright stars.
- Even the sky again afterwards, without the cells near bright stars, large galaxies
  and clusters.
- The gain belongs to the instrument. Derive it from your own stars' profiles against
  reference stars of the same magnitude. On the accepted picture it was 1 inside
  13 arcsec, 1.4 near 27 arcsec, 0.5 at 90, 0.1 at 300 and 0.025 at 700 arcsec. Solve
  the starlight curve again when the tone curve changes.

Evidence so far: accepted on one picture, for three stars of magnitude 7.8 to 8.3.
Whether one gain carries to other targets of the same instrument has not been tested.

An earlier picture whose glows were accepted reduced them for its brightest stars only
(magnitude 7.4 to 7.5), on the linear master before deconvolution, with
`g = ((1 + (r0/a)^2) / (1 + (r/a)^2))^(beta/2)` beyond `r0` = 18 px, `a` = 12 px and
`beta` 0.38 to 0.48 at 0.65 arcsec per pixel. Applied to some stars only, such a gain
shrinks their glows against the rest of the field; the gain by distance replaces it.

### Shape

A glow is round. At one brightness, compare its radius along the spike directions with
its radius on the diagonals: 1.00 is round, 1.41 is a rhombus. The ratio must not exceed
that of the unprocessed master. Measure every star with a visible glow, the
medium-bright ones too: rhombic glows on medium stars were rejected on three pictures.
Deconvolution star settings and direction-dependent glow steps have produced them.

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

- **One colour per star**, from the rim of the centre to the end of the glow. The
  recorded glow changes colour with radius because diffraction and scattered light scale
  with wavelength: that is the instrument, not the star. A gold inner glow with a blue
  outer glow and a cyan rim on the centre was rejected at sight. Change the colour layer
  only: the sum of the three channels stays in every pixel.
- **One colour means one hue.** Toward the white centre the saturation falls, as it does
  when each channel goes through the curve by itself. In the version the author chose, a
  part of the star light went through the curve that way; all of it, with the saturation
  raised in return, left colourless centres and coloured fringes. Hold the hue of blue
  stars while doing it, or they turn cyan on the way to white.
- **Colour and brightness must be equally sharp.** Build the colour image that way from
  the start: repairs of the rim afterwards did more harm than the rim.
- Before giving a star one colour, bring the channels' star profiles in the colour image
  to one shape. A 4 % mismatch became a colour ring at 40 to 50 px.
- The red, green and blue beads along a spike are diffraction and are in the raw channel
  masters. Check there before calling them a defect.
- Star colour comes from the calibrated, unsharpened image: over about 3 px round the
  star, not at the peak pixel (the channel with the narrowest star image wins there),
  and from the light above the local background, or the gaps between stars are tinted.
- Sharpening an RGB image gathers the green of faint stars more than their red and
  blue. Print green over the mean of red and blue by brightness class for the
  unsharpened calibrated image and for the render: they must agree.
- A green cast on blue and near-white stars: calibrate green on the stars' own colour
  sequence (green against the mean of red and blue, as a function of `ln(B / R)`).
  Clamping green to the larger of red and blue only pins those stars at cyan.
- A white reference taken on a reddened field exaggerates the blue side of the star
  colours.
- Leave the spike arms of bright stars out of every green or colour correction, and
  prove pixel by pixel that the arms kept their strongest channel.
- Before handing over, print the share of faint star peaks whose strongest channel is
  green, and look at a 4 x zoom.

## Dense star fields

- **Two kinds of light, two treatments,** each by one rule for the whole frame: the
  light between the stars (a low percentile in small cells) and the star light. The glow
  of a star cloud asks for a shallow curve, and under that curve star glows stay small,
  faint stars weak and dust flat. For the light between the stars see `sky-background`,
  "Dark nebulae in a star field".
- **The star light gets a stretch of its own,** a power law without a plateau. On one
  accepted picture it was `P (1 + 300 / (P + 8))^a`, `a` between 0.25 and 0.30, with `P`
  the round light between a star's spikes in ADU; far out, where a crowd hides a single
  star's own light, `P` was the average wing measured on the same picture (say so in
  the description). Decide the gain on light averaged over about a pixel, and only above
  the noise.
- **Take the light that the faint stars gain off the light between them,** averaged over
  about 200 px. Otherwise the dark parts brighten. Not under the glows of bright stars:
  there it digs a dark ring.
- **Choose star sharpening by a count** at equal display height: points that have a
  catalogue star of their own, and points that have none. On that picture 0.50 instead of
  0.25 raised the first from 60 to 71 per square arcminute; the second stayed at 11 %.
  Jurors have not seen it; on a nebula field they marked 0.25 as too strong (see "Size").
- **Threads between crowded stars.** Where one channel falls below the local floor, the
  gap turns red or blue. Give gaps the colour of the light around them as a logarithmic
  mean; in a plain mean one bright star tints its small neighbours.
- Planetary nebulae and other objects that are no stars stay out of every star rule.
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
- The radial display profile of every bright star: monotone, largest step under about
  0.005 to 0.01, the same colour along the radius.
- The glow against the far sky. Take the sky at 330 to 470 arcsec from the star. A tool
  that takes it 3 to 4 arcmin from a magnitude 8 star is still inside a wide haze and
  cannot see one.
- The brightest stars in a field of 10 arcmin beside reference stars of the same
  magnitude. A crop of 100 to 200 arcsec does not show a haze of 2 to 4 arcmin, and a
  crop of 100 to 180 px does not show a dark disc of 400 px.
- A dark-ring scan of every star, against the same scan at random sky positions.
- The shape ratio on every star with a visible glow, against the unprocessed master.
- After any change of a glow, the glow's radius at a fixed display level still grows
  with brightness under one rule.
