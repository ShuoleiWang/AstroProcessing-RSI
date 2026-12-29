---
name: pre-delivery-review
description: Review a finished deep-sky astrophoto before showing, delivering or submitting it. Covers the checks to run and where to look, what juries mark down, blind comparison, what counts as done and as accepted, and how to export. Use before handing over any candidate or final picture, before a submission to a juried site or a competition, after an author or a jury marks defects, and when writing the description of how a picture was made.
---

# Pre-delivery review

A defect you can see in a 100 % crop is one the author sees at once. Passing numbers do
not mean the picture looks better: show the side-by-side with the previous version.

## Numbers first

- Run `astro-rsi gates` on the picture. Explain every `VETO` and every `NOT_MEASURED`;
  `NO_VETO` is not approval.
- Run a whole-frame "what changed against the accepted version" comparison that is
  blind to your intentions (change per block in level, colour and sharpness) and look
  at its worst tiles. One such check exposed faults that purpose-built checks had
  passed for days.
- Before trusting a check:
  - run it on a version known to be bad, to prove it can fail;
  - make it abort on an empty sample (a NaN compares false and passes silently);
  - make it reach beyond the range of the rule it checks.
- Open only crops of a render that passed. Every view you open is judged as a candidate.

## Where to look

| View | What shows there |
|---|---|
| Whole frame | smear, veils, the subject's standing, star proportions, masks |
| 30 to 50 % | mottle, steps at a subject's edge, panel boundaries |
| 100 % | grain, faint stars, texture, colour noise |
| 3 to 8 x on the brightest stars | cores, rims, rings, spike colours |
| Small stars inside a bright star's glow, stars on nebula | dark rings and pits |
| The brightest stars in a field of 10 arcmin, beside reference stars of the same magnitude | a wide haze of scattered light, an outer circle, a dark disc |
| Medium-bright stars with a visible glow | rhombic glows |
| A map of the light between the stars, beside the untouched stack | dust on one dead level, emission turned grey, patches |
| The tiles where this version differs most from the last, at 400 % | outlines, hard edges, arcs and tinted pixels that a repair made |
| The colour layer alone, `0.5 + (RGB - Y) x 6`, on the brightest galaxies | flat colour discs, grey halos, colour noise |
| The bright core | lost detail near white |
| Frame edges and overlaps | borders, seams, steps in noise |
| Both sides of a symmetric subject, inside and outside every mask | uneven texture |

## Checklist

| Element | Must hold | Skill |
|---|---|---|
| Stars | white-hot centre from the curve, one colour through the glow, no ring, plate, hard edge or pit; glow round, growing with brightness, no wide haze far out; spikes keep their colours; size near the stack's | `star-rendering` |
| Galaxies | colour falls off with the light out to the faint edge; no flat disc of colour with a hard edge and a grey halo | `deep-sky-processing` |
| Faint stars | not smeared away, not green, not equal dots | `star-rendering` |
| Sky | about 0.09 to 0.10, no pixel at zero, neutral over the whole frame | `sky-background` |
| Grain | the stack's own; fine bands not zero; 4 px to 1 px ratio at most about 1.5 | `sky-background` |
| Faint light | no veil, smoke or shelf; nothing shown below its proof | `sky-background`, `image-fidelity` |
| Subject | brightest thing in the frame; edge from its own pixels, no mask look | `sky-background` |
| Core | detail kept; below about 0.85 of the display range | `deep-sky-processing` |
| Truth | nothing drawn, generated or borrowed; evidence kept | `image-fidelity` |

## What juries marked down

Findings of juried reviews of pictures made by this project, with the cause found in
the chain afterwards.

| Finding | Cause | Do instead |
|---|---|---|
| Stars overly reduced; halos, fringing | star sharpening at 0.25 halved every field star; a star curve drawn closer gave hard-edged discs with a coloured rim | correct-only deconvolution, one standard star curve |
| Deconvolution artefacts, sharpening too strong | non-stellar sharpening at 0.9, plus a display gain of 2 to 4 x below 2.5 px that printed a worm-like texture | lower non-stellar sharpening; display gains about 1 at the pixel scale |
| Dark rings round stars | small stars inside a bright star's modelled glow; the ring check covered isolated stars only | no modelled glows; check stars inside glows |
| Noise in faint areas, and noise reduction too heavy | not enough depth for the stretch chosen | more exposure, or show less of the faint end; keep the fine grain |
| Core close to overexposure | display level 0.85 to 0.88 on the brightest structure | compress the highlights or add short exposures |
| Seams and mask edges | a dust edge drawn from 0.09 to 0.22 within about 200 px; a panel-overlap step in noise | gentler contrast at the edge; even the noise across overlaps |

A later picture on the plain chain drew none of these findings: correct-only
deconvolution on the star image, StarXTerminator, one standard star curve with gradual
white centres, green calibrated on the stars' own colour sequence, spike arms left
alone, the stack's fine grain kept, and no layer coarser than the rest of the picture.

When a site allows one resubmission, measure the jurors' marked crop itself before
calling a point answered. A proxy chosen by you can change while the marked stars do
not.

## Compare blind

Before a new version is called better than the one it replaces:

- Give both pictures to two reviewers who have seen neither (fresh assistant sessions
  will do), under random letters, as a thumbnail, at screen size and as the same crops at
  100 %. Do not say which is new, who made it or what changed.
- Ask for a preference in percent, the reason, and the weakest point of each picture.
- In one series four versions in a row lost to the one they were to replace, one of them
  after its maker had called it a clear step forward. The fifth won and was delivered.
- A reviewer's estimate compares two versions. It does not predict a jury and it is not
  the author's verdict.

## Done

- A defect visible in your own crops blocks delivery. Fix it, or say plainly "not done,
  this is wrong". Do not file it under known limits.
- One exception, and it is the author's to make: a fault that shows only from 300 % in a
  few places, when every repair does more harm. Name the fault, its place and what the
  repairs cost. In one picture 9 of 75,000 stars had a faint dark blue rim. One repair
  turned other stars cyan, one drew hard edges round the glows of the crowded field with
  every count clean, and one changed 10 to 38 % of the pixels there. The rim stayed.
- Before claiming that something is untouched (the halos, a companion galaxy, the
  sky), measure the difference from the accepted version there. It must be about zero.
- A candidate labelled unfinished, with its residuals named, is welcome early. That is
  not a claim of done.
- After a rejected full frame, the next thing shown is a window beside the reference at
  equal angular scale, and the author decides before another full render.

## What counts as accepted

A method is reused only when its picture was accepted, so record verdicts exactly.

- Write down what the author said, in the author's words, with the date and what it was
  about.
- An approval covers the part that was named. An accepted glow does not accept the star
  colours, the spikes or the galaxies of the same picture.
- These are not approvals: a picture chosen for upload, a picture the author stopped
  commenting on, a picture liked at a glance, a final version nobody commented on.
  Label them as what they are.
- A jury's marks say what the jury saw. They do not say that the author accepts the
  method, and a picture can score well while it breaks one of the author's rules.

## Export

- One full-resolution file per version, in the native orientation. No previews and no
  downscaled copies unless asked.
- Ask the author which format. This project's author takes a JPEG (4:4:4 chroma, sRGB
  profile), as small as the loss stays invisible, and a 16-bit TIFF only on request. Keep
  the 16-bit render in the work folder for later exports.
- To make a JPEG small without visible loss, keep the lowest chroma terms of the
  quantisation table fine: dark brown dust holds two to four levels of colour, and coarse
  steps break it into green and red blocks. Star fields gain from a flatter luminance
  table. Measure with a perceptual metric (SSIMULACRA2) in several windows, the darkest
  among them, and look at brightened dark parts at 300 %. A star field of 128 megapixels
  went from 150 to 50 MB this way, at a score of 88 in its worst window.
- Look at the 8-bit file for contour steps in the background.
- Insets and comparison boxes at full resolution: never downscale the field to fit an
  inset. Upsample at most 3 to 4 x, with a Lanczos kept inside the source's local range
  (plain Lanczos rings round stars).
- Create-only: every version goes to a new folder with its measured numbers and its
  stated limits. Nothing is overwritten.
- Write the description from the list of steps, exactly (see `image-fidelity`).
