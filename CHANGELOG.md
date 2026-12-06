# Changelog

Notable changes, newest first. Versions follow [Semantic Versioning](https://semver.org/);
before 1.0 a minor version may change the public surface.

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
