# Changelog

Notable changes, newest first. Versions follow [Semantic Versioning](https://semver.org/);
before 1.0 a minor version may change the public surface.

## 0.2.0 (unreleased)

The frame of the loop: a run from masters to a published, recorded candidate.

- `astro-rsi run`: takes a set of masters to a new folder with a candidate picture
  (`candidate.tif`), the value of every gate on it, a review sheet (`review.md`) and a
  receipt (`receipt.json`). The folder is written in a staging folder and renamed
  into place, so it appears whole or not at all; an existing folder is refused; a
  failed run leaves nothing. The exit code is that of the gates, and a candidate
  with a veto is published with the veto on record.
- The candidate of this version is a starting point: the red, green and blue masters
  (or the luminance master, or the only master), each from its own sky through one
  tone curve that puts a neutral sky at 0.10 and clips no sky noise. No PixInsight
  process runs yet.
- The receipt is canonical JSON whose `receiptId` is its own SHA-256 without the wall
  times: two runs of the same masters by the same version have the same id. It records
  every master's and every output's SHA-256, the measured conditions, the tone curve,
  the ranges and every gate result.
- `astro-rsi verify`: checks a published folder against its receipt (the receipt's
  canonical form and id; exactly the recorded files, each with the recorded size and
  SHA-256) and names the first difference.
- `skills/`: a library of processing experience for AI assistants in the Agent Skills
  format (the default chain, star rendering, sky and background, image fidelity, the
  review before delivery, PixInsight automation), with `AGENTS.md` as the entry point
  and links from the folders in which assistants look for project skills.
- `skills/`, second round, from the deep galaxy fields processed since:
  - `star-rendering`: look at the untouched stars before any star step; the form every
    accepted change of a glow had (the star's own profile times one smooth gain, the
    same in every channel, ending in nothing); the wide haze of scattered light round
    bright stars and its accepted reduction by one gain by angular distance; glow shape
    (round against rhombic); one colour per star; the glow steps that were rejected and
    what each produced; checks against the far sky and in fields of 10 arcmin.
  - `deep-sky-processing`: a section on deep galaxy fields (galaxy colour that falls
    off with the light, star removal and catalogues there) and the untouched-first
    rule in the default chain.
  - `sky-background`, `image-fidelity`: cirrus is tested against a far-infrared dust
    map before it is lifted; a feature is named only after it was checked.
  - `pre-delivery-review`: what counts as accepted (an approval covers the part that
    was named), new places to look, and the export rule: one full-resolution file in
    the format the author asks for, instead of a 16-bit TIFF by default.
- `skills/`, third round, from a dense star field with dark nebulae:
  - `star-rendering`: star light and the light between the stars treated apart, the
    stretch for star light, glow size judged over the whole frame, sharpening chosen by a
    count against a catalogue, one hue with a white centre, colour as sharp as the
    brightness, and what each rejected step produced.
  - `sky-background`: dark nebulae in a star field (dark but not dead, one function of
    the recorded light, the recorded colour, the map of the light between the stars).
  - `deep-sky-processing`: a section on dense star fields.
  - `pre-delivery-review`: blind comparison before a version is called better, when a
    small fault may stay, a JPEG as small as the loss stays invisible.
  - Removed from `star-rendering`: the upper limit on the saturation of blue stars,
    which later measurements put in question.

## 0.1.0 (unreleased)

The foundation: no rendering recipe yet.

- `astro-rsi doctor`: what this machine has for the PixInsight steps
  (PixInsight and its modules, RC-Astro models, the Gaia and MARS databases, the
  filter curves named in the configuration, and which step builders are proven on
  the installed version).
- `astro-rsi preflight`: reads the folder Ultra-Fast WBPP published, checks
  every master's SHA-256 against the engine's receipt, measures sky, noise, stars and
  sampling per channel, and reports what the data can and cannot show.
- `astro-rsi gates`: measures the defects of a finished picture with nine gates
  and judges each value against a range; a gate can veto, it cannot approve. The exit
  code says whether every value that has a range was measured and lies inside it.
- `astro_rsi.pi`: the PixInsight bridge as a library. A session of steps runs in
  a new, unattended PixInsight instance; every parameter is set explicitly, every
  saved file is verified by reading it back, the RC-Astro settings file is kept
  byte-identical, and a session never starts beside a PixInsight it did not launch.
