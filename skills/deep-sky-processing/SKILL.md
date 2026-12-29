---
name: deep-sky-processing
description: Plan and carry out the post-processing of a deep-sky astrophoto from linear masters to a finished picture. Covers the default chain, the rules a finished picture must meet, and how to iterate with its author. Use when asked to process, render, redo or improve a deep-sky picture, before choosing any tool or setting, and to find which of the other skills applies.
---

# Deep-sky processing

The simplest chain that shows the data wins. Every rejected picture behind these rules
was rejected for something a processing step had added: a drawn-closer star, a modelled
glow, a blurred layer, a custom colour pipeline, a sharpening gain below the resolution.
Start plain. Add a step only for a defect you can name, and say that you added it.

These rules are not per object. They describe what a clean, real-looking picture is, so
read them before the first render of every new target.

## What a finished picture must be

1. **Everything visible is in the data.** Nothing drawn, generated or borrowed from
   another picture. See `image-fidelity`.
2. **Stars look like stars.** A white-hot centre that grows with brightness, the star's
   colour in its glow, a glow that grows with brightness, no dark ring, no flat disc, no
   hard edge. See `star-rendering`.
3. **The sky is dark, not black, and keeps the grain of the stack.** No smear, no
   mottle, no veil, no pixel at zero. See `sky-background`.
4. **The subject stands out.** The brightest thing in the frame is the subject. A strong
   stretch that shows every faint star also brings every region to the same brightness.
   Compare the large-scale brightness ratio between regions with the linear data's.
5. **No sign of a mask.** No edge, step, ring, shelf or rectangle, and no change of
   sharpness or grain where two treatments meet.
6. **The bright core keeps its detail.** A core shown at 0.85 or more of the display
   range was marked by a jury as close to overexposure.
7. **Galaxies keep their colour to the edge.** Colour falls off with the light. No flat
   disc of colour with a hard edge and a grey halo round it.

## The default chain

1. **Check the masters first.** Run `astro-rsi preflight`. When a master shows blotches,
   corner glow, or a star halo much larger in one channel than in the others, diagnose
   it before processing (see `sky-background`, "Before removing a gradient").
2. **Luminance.** When the picture uses a luminance, use the inverse-variance
   combination of all broadband masters rather than the L master alone: it is free
   depth. Check which channels went into it; a channel with clearly wider stars stays
   out.
3. **Gradient.** Remove only what you diagnosed. In a field with no empty sky a
   background model removes signal.
4. **Colour calibration** on the unsharpened linear image (spectrophotometric
   calibration against a catalogue). Colour comes from this step. Never hide a cast
   with a green-removal tool before finding where the cast comes from.
5. **Deconvolution.** BlurXTerminator in correct-only mode is the default. Choose any
   sharpening by measurement:
   - on features near 2 sigma per pixel use none (it adds texture that is not there);
   - a picture with non-stellar sharpening at 0.9 was marked by jurors for
     deconvolution artefacts;
   - star sharpening shrinks every star (see `star-rendering`, "Size").
6. **Noise reduction** after deconvolution, at full resolution, and limited (see
   `sky-background`, "Smear and mottle"). Depth comes before denoising.
7. **One monotone tone curve** for the whole picture.
   - Put the sky at about 0.09 to 0.10 with the low end of the curve.
   - Anchor white on the brightest extended light, not on the peak of the brightest
     star. With white on a star's peak every faint object is compressed: the picture is
     dim and flat and the star's glow is a dim ball.
8. **Stars.** First look at the untouched master through the final curve: what reads
   as fake round a star was nearly always added by processing. Where a star layer is
   used, it goes through one standard curve and is screened on. In a deep galaxy field
   leave the stars in the picture, or gate the star layer on a catalogue (see
   `star-rendering`).
9. **Saturation** with a curve under a lightness mask: none at the sky, full from a
   lightness of about 0.2. Saturation applied at every lightness amplifies colour noise
   at the sky and turns faint stars green.
10. **Local contrast**, if any: gains that rise with scale and are about 1 at the pixel
    scale. A gain at scales below the resolution amplifies grain and deconvolution
    residue; it printed a worm-like texture that jurors marked as over-sharpening.

For colour in PixInsight use the standard path: ChannelCombination, SPCC,
BlurXTerminator, one linked stretch, LRGBCombination, a saturation curve under masks.
Custom colour pipelines (ratio chroma from a separately stretched image, saturation
multipliers, forced star colours) were rejected every time they were tried.

## Deep galaxy fields

Galaxy clusters, lens fields and other fields of many small galaxies.

- **A star-removal tool removes compact galaxies and lensed arcs too** (see
  `star-rendering`, "Dense star fields"). Leave the stars in, or gate the star layer on
  a catalogue.
- **A star catalogue lists galaxy nuclei as stars.** Separate stars from galaxies before
  any step that acts at catalogued positions.
- **Colour falls off with the light.** A colour rule that switches between "structure"
  and "grey" paints every galaxy as a flat disc of colour with a hard edge and a grey
  halo; it was rejected as a fault of the whole picture, not of one galaxy. Olive, green
  or cyan outskirts are amplified colour noise, not colour.
- **Check the colour layer alone** before delivery, `0.5 + (RGB - Y) x 6`, on the
  brightest galaxies: the colour falls with the light, with no edge and no grey ring
  where the light still stands above the sky.
- **Sky near 0.09** of the display range, as an average over the sky.
- **Bright field stars** carry most of what can look fake here (see `star-rendering`,
  "Look at the untouched stars first" and "The wide haze of scattered light").
- **Name a feature after checking it** (see `image-fidelity`): an arc near a cluster is
  called a lensed image only after comparing it with space-telescope imagery.

## Dense star fields

Milky Way star clouds, often with dark nebulae in front.

- **Star light and the light between the stars are treated apart,** each by one rule for
  the whole frame (see `star-rendering`, "Dense star fields").
- **The dark parts carry the picture.** Keep them dark, with the gradation and the colour
  the stack holds (see `sky-background`, "Dark nebulae in a star field").
- **More light in the star cloud is not a better picture.** Three versions that differed
  mainly in a brighter cloud lost blind comparisons with the version they were to replace.
- **Processing cannot supply a subject.** When every reviewer misses one, stop: framing
  and depth are settled before the exposure.

## How to iterate

- **Measure before you change.** Compare with the previous version, with the
  least-processed data, and with a named reference picture resampled to the same grid.
- **Show a candidate early.** A large region at 100 %, lossless, one file per variant,
  labelled unfinished with its known residuals. The author's eye is the calibration;
  gates and checks only find the defects someone already listed.
- **Asked for a change without an amount** (darker, less green): give a few graded
  full-size versions with their numbers. When the versions differ only in what a
  measurement shows, choose yourself and say which and why.
- **When the author marks places on a picture**, list each mark and its cause before
  changing anything.
- **When one defect is traced to the processing**, audit the whole frame for the same
  class with a measurement and fix it with one rule.
- **When the same element needs a second patch**, stop and go back to the untouched
  render of it. Each fix of a star broke another property of the same star: look at
  core, glow, spikes and colour of the same stars side by side with the raw stack, the
  last version and a reference star.
- **Weigh a repair against its fault.** After two or three attempts that each harm more
  than they mend, leave a small fault, name it, and let the author decide (see
  `pre-delivery-review`, "Done").
- **When a look is rejected twice**, stop varying the same construction. Find how
  accepted pictures build that element and use their construction.
- **A rule keyed on a typed position or a target's name is a manual step.** State it in
  the picture's own measurements (noise, sky level, star width, saturated share).
- **Never report "finished" with a defect you can see in your own crops.** See
  `pre-delivery-review`.

## With this repository

| Command | Use it to |
|---|---|
| `astro-rsi doctor` | see what this machine has for the PixInsight steps |
| `astro-rsi preflight MASTERS` | verify the masters and read what the data can show |
| `astro-rsi run MASTERS --output NEW` | publish a candidate with its gate values and a receipt (in this version a starting point: one tone curve, no PixInsight stage) |
| `astro-rsi gates PICTURE` | measure the listed defects of any finished picture |
| `astro-rsi verify FOLDER` | check a published folder against its receipt |

A gate result of `NO_VETO` is not approval, and `NOT_MEASURED` is never a pass. The
Python package `astro_rsi.pi` runs PixInsight sessions; see `pixinsight-automation`.

## Which skill next

| Question | Skill |
|---|---|
| Is this structure real? May I add or emphasise it? | `image-fidelity` |
| Stars, halos, spikes, star colour, dense star fields | `star-rendering` |
| Sky level, gradients, noise reduction, dust and cirrus, mask edges | `sky-background` |
| Is it ready to show or submit? How do I export it? | `pre-delivery-review` |
| Running PixInsight from a script | `pixinsight-automation` |
