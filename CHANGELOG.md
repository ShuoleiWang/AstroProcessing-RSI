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
