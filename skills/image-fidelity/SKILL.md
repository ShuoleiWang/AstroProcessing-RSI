---
name: image-fidelity
description: Keep a deep-sky astrophoto true to its data. Covers what processing may and may not add, how to prove that a faint structure is real, the limits of deconvolution and of resolution, and the evidence to keep with a finished picture. Use before any step that adds or emphasises structure (texture, dust, filaments, stars, detail layers), when asked for more stars or more detail than the data show, when a result looks fake, and before describing how a picture was made.
---

# Image fidelity

## The rule

Every point and every structure visible in the finished picture traces back to
measurements of the sky.

- No star, dot or texture that is drawn, placed by hand or made by a random number
  generator. That includes filtered noise used as fill, however natural it looks.
- No pixels and no positions from another picture. A reference picture may set the
  strength of a filter through its statistics; it never supplies texture.
- No generative fill.
- Processing may reshape what was measured: deconvolution, tone curves, scale-dependent
  gain. Say which were used and how strongly.
- A wish for a structure ("the edge should have spikes") is answered with what the data
  hold and the exposure it would take to show more, not with a filter that makes it.

## A filter can make the structure it looks for

A directional filter turns pure noise into the structure it was built to find: a radial
filter gives radial bristles, a band-pass gives blobs of its own size. The eye cannot
tell these from real structure, so the eye is not the test.

- **Look at the least-processed data first.** Put the star-free stack, smoothed only by
  a Gaussian at the stars' width, beside the layer the picture shows, with the
  per-pixel S/N. If the layer shows structure the stack does not, the layer is the
  fault; no edge rule or blending repairs it.
- **Proof of a faint structure:**
  1. two independent halves of the data, each star-free, with the pixels under stars
     given no weight (with stars left in, a control region correlates as strongly as
     the subject);
  2. the correlation between the halves inside the subject, against a control ring and
     against the same filter turned by 90 degrees;
  3. show the band only where the correlation `rho` stands 2 sigma above the control,
     at a weight of `2 rho / (1 + rho)`;
  4. tell the author the share that is real and the exposure that would raise it.
- **Halves that share the flats prove nothing about the flats.** A faint large-scale
  layer from broadband data must also agree between the two pier sides (East against
  West, and East against West turned by 180 degrees).
- Night-to-night repeatability proves "fixed on the sky", not "dust": star residue and
  scattered light repeat too.
- Validate a denoiser's fine detail with two inputs of independent noise before
  trusting it.
- Fine structure near the noise that carries the picture is what an editor or a jury
  will question. Show it only at the strength the proof supports.
- A lift of the faint end adds dots the data do not confirm. In one deep field about two
  thirds of the faintest dots (display 0.02 to 0.04) were not confirmed between two
  halves of the data; brighter sources were.
- **Name a feature after checking it.** An arc near a galaxy cluster is called a lensed
  image only after comparing it with space-telescope imagery of the field. In one field
  only the giant arc was a lensed image; the other "arcs" were chains of small galaxies.
- **Cirrus is checked against a far-infrared dust map** before it is lifted or named
  (see `sky-background`).

## Deconvolution

- BlurXTerminator in correct-only mode is the default.
- On a feature near 2 sigma per pixel, non-stellar sharpening at 0.25 doubled the added
  fine texture (+23 % against +10 % for correct-only) while the sky's texture moved by
  less than 1 %: detail that is probably invented. Use none on such features, and judge
  by the feature's flux, the sky noise, and the high-pass rms of feature against sky.
- A display gain at scales below the resolution amplifies grain and deconvolution
  residue. It is not detail.

## The resolution limit

- Count the stars the data hold and the share already shown. When most are shown, the
  field is at its resolution limit, and no deconvolution, catalogue or lifting trick
  adds real stars at equal star size. Sharper data does.
- "Show as many stars as possible" is judged on real stars: count detections, match
  them against a catalogue, and report what each variant shows of them. Never trade
  them for smoothness without saying so.
- A lack of depth is settled by exposure, not by processing.

## Keep the evidence

Keep these with every finished picture, and offer them when the picture is questioned:

- a plain stretch of each master at the picture's framing, with nothing applied but a
  standard stretch;
- the list of steps: tool, version, settings, and the channel each one ran on. Write it
  exactly. "Correct-only deconvolution" must be true for every channel it is said of;
- the receipt of the run (`astro-rsi run` writes one; `astro-rsi verify` checks the
  folder against it);
- the proof for any emphasised faint structure.

Disclose machine-learning tools (deconvolution, star removal, noise reduction) in the
description, and that fine texture can include amplified noise.
