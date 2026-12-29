---
name: sky-background
description: Set the sky level, remove gradients without removing signal, reduce noise without smearing, and show faint extended light (dust, cirrus, outer halos) in a deep-sky astrophoto. Also covers dark nebulae in star fields. Use when a background looks dirty, smeared, mottled, foggy, painted, too black or masked, when dust looks dead black or grey, when a gradient or blotch must be diagnosed, before any background model or noise reduction, and before adding any faint-structure layer.
---

# Sky and background

## Level

- A mean sky of about 0.09 to 0.10 of the display range. It is a guide, not a fixed
  number, and local variation is fine. The firm part: never dead black. No pixel at
  exactly zero; use a soft floor.
- Set the level with the low end of the tone curve. Never level the sky with a spatial
  mask: it leaves a step at the subject's edge.
- A tone parameter named "sky" is not the histogram mode. When the author names a
  level, calibrate on the mode of the finished picture.
- A sky held at 0.10 under a gentle curve hides dust and panel errors. Stretch a binned
  copy hard first and look.

## Before removing a gradient

Find what it is. The fix differs for each cause.

- **Flat error or light?** Over nights with different sky brightness a flat error keeps
  a constant depth in percent of the sky; scattered or real light keeps a constant
  depth in ADU. Fit `depth = a + b * sky` per place.
- **Where is it fixed?** The odd part under a 180 degree rotation between pier sides
  tells camera-fixed from sky-fixed from pointing-dependent.
- **Equal in ADU across filters** means a bias or dark offset, not light. A bias master
  a few months old was 3 ADU off and showed as a corner glow.
- **Compare the master with its own raw frames**: ring medians round the brightest star
  or galaxy against the mean of the calibrated, registered frames. A stacking
  normalisation can add light round bright objects in one channel; the quick sign is a
  halo much larger in that channel than in the others.
- **A field with no empty sky** (Milky Way star fields, large nebulae): a smooth lower
  envelope is sky plus unresolved stars, dark-nebula contrast and emission. Map the
  model before subtracting it (luminance and colour differences) and look for
  structure; compare the red excess with an H-alpha survey. Remove only a constant per
  channel plus a low-order surface, and say how strong the rest is.
- Lifting faint light needs this order: gradient, then scattered light, then the lift.
  Without the gradient removed, the corners count as sky and nothing can be lifted.
- **Cirrus or flat residue?** Before lifting faint "cirrus", compare it with a
  far-infrared dust map (IRAS 100 micron, or the extinction map made from it) on the
  same grid. In one field the luminance followed the dust map with a correlation of
  about 0.8: real. In another the "cirrus" was residue of flats that had been made from
  the same sky, and East agreed with West all the same.
- **After reducing the glows of bright stars, even the sky again**, without the cells
  near bright stars, large galaxies and clusters (see `star-rendering`). A sky model
  made before the glows changed leaves dark patches beside the stars.

## Smear and mottle

"Smear" covers two things: blurred, low-contrast structure, and mottled noise blotches
of 4 to 48 px on what should be smooth. Both hide faint stars and both are judged on the
whole-frame view first.

- **Depth before denoising.** A jury that marks noise in the faint areas and too much
  noise reduction in the same picture is saying the faint parts lack signal. Processing
  cannot settle that.
- **Denoise at full resolution only.** A heavy denoise on a reduced copy that is
  enlarged again is the same smear by another route. NoiseXTerminator at 0.9 on the
  full-resolution image kept structure on which two independent half stacks agree at
  0.9 down to 6 arcsec; the quarter-scale run reached 0.34.
- **Limit.** Keep the ratio of 4 px grain to 1 px grain at or below about 1.5 (three
  accepted pictures of two kinds measured 1.50 to 1.53). A field that is already
  coarser than that before denoising gets none.
- **The fine bands must not be zero.** A background with nothing below 4 px passes
  every "not dirty" check and is what a jury calls noise reduction too heavy; in an
  8-bit file its gradient also breaks into contour steps. Keep the stack's own
  pixel-scale grain: a display rms near 0.005 held on one accepted picture, 0.008 was
  judged noisy.
- NoiseXTerminator at its defaults removes noise at 1 to 4 px and leaves 4 to 64 px
  untouched. Anything lifted afterwards shows that mottle.
- **No added detail below the noise.** A band whose common-signal S/N is under about 2
  is not shown. After any added detail or texture, measure the star-free background per
  scale (4-8, 8-16, 16-32 px) in a faint area against the previous version and stay
  within about 1.5 x.
- Gate any enhancement by the agreement of two independent stacks (luminance against
  the colour channels, or two halves) beyond their noise. Amplify the dark side (dust)
  at small scales, not bright clumps.

## Faint extended light

- **Veto: no layer that is not the data through a tone curve.** No blurred-star glow,
  no tinted Gaussian band layers screened over a sharp picture, no blurred veil. Each
  was rejected at sight as dirty or smeared.
- **A layer much coarser than the picture cannot be shown.** If its finest proven scale
  is more than 2 to 3 x coarser than the rest of the picture (stars, narrowband
  structure), say that this data cannot show it and do not render it.
- **How accepted pictures show dust:** the star-free broadband picture itself, denoised
  at full resolution, in its real colour.
- **Lift by scale only as far as the data support.** An octave whose signal share is
  under about 0.8 is mostly noise. Keep the lift positive and multi-scale: a single
  band-pass boost makes smoke blobs of one size; a symmetric boost digs black holes
  between the clouds.
- Compare tiles at the same angular scale with two or three accepted pictures of
  similar fields: local contrast, darkest 5 % over the median (0.60 to 0.86 there),
  grain, the slope of the power spectrum. Real faint dust is light on a dark floor,
  with grain.
- **Prove it first** (see `image-fidelity`): two independent halves, and for
  large-scale broadband light the pier-side test. Check the scattered-light discs of
  bright stars (see `star-rendering`).
- When the field's dust is too faint to show strongly, say so.

## Dark nebulae in a star field

- **Dark, not dead.** The dark parts of a star field are dark, and the dust in them
  still shows gradation, its recorded colour and the faint stars recorded there. A dust
  cloud on one level looks dead black, however bright that level is.
- **One function of the recorded light.** Below the level of the thin star field, the
  level shown is one rising function of the recorded light between the stars, the same
  for the whole frame. A gain that falls with the surroundings pressed three clouds of
  different depth onto one grey level. A local-contrast boost drew bright rims along the
  dust, and mottles.
- **Dark parts too bright: the stretch or the background?** Compare places with equal
  star counts. When they hold equal recorded light, it is the stretch.
- **Keep the recorded colour,** corrected by one factor per channel for the whole frame.
  Giving the light between the stars the colour of the nearest faint stars painted real
  red nebulae grey. Near zero a ratio of channels is noise: add a little of the usual
  dust colour to every channel before taking it.
- **Map the light between the stars** for every version, picture beside untouched stack:
  the 20th to 25th percentile in cells of 16 to 64 px. Dark and bright come in the same
  order, emission is not grey, no patch is new. This map showed at once what star checks
  and whole-frame looks had passed for several versions.
- **Nothing is swallowed.** Find the sources of the untouched stack inside the dust and
  look each one up in the picture.

## Edges, masks and zones

- **Anything laid round a subject by position reads as a mask**: a ring-mean profile, a
  circular taper, a sector mean, a weight from the subject's blurred shape. Show a
  layer by its own value only: a toe that starts from zero and full value above it.
- A gate with a threshold above zero cuts a contour. A texture ended at a fixed radius
  leaves the light beyond it as a smooth shelf.
- A subject of another colour on a raised floor: never subtract the floor under it. The
  field passes under the subject unchanged and the subject's light is added.
- Never subtract a black point that the subject's inside barely exceeds; gate instead.
- Check every zone boundary (blend radius, mask edge, model reach) on a hard-stretched,
  star-masked sky map. Ring medians outside a subject must fall monotonically in
  several directions.
- Where two renders are blended, sharpness and grain must not step. Check the whole
  frame, and both sides of a symmetric subject.
- A pedestal hides everything under it. Before removing one, look at what lies
  underneath at the new display slope.
- Mosaics: print the dark pixels' colour over a grid of the whole frame, never one
  tile. The boundary of a panel overlap (a step in noise) and a dust edge drawn steeply
  against dark sky were both marked by jurors as seams. Crop an uneven border rather
  than fill it.

## Checks

- `astro-rsi gates`: `sky_level` with `dark_gap` and `dark_patch`, `sky_mottle` by band,
  `sky_neutrality` with `tiles` and `green`, `texture:flat_patch`, `black_clip:p0.1`.
- Noise by scale of the star-free background, against the previous version and against
  a reference on the same grid.
- The whole frame and 30 to 50 % views for smear, veils and masks; 100 % for grain.
