# AGENTS.md

Guide for AI assistants working in this repository. People: start with
[`README.md`](README.md).

## What this is

AstroProcessing-RSI takes the linear masters a stacking run published and post-processes
them into a finished deep-sky picture, driving PixInsight where needed, with every step
measured and recorded. Python package `astro_rsi`, command `astro-rsi`. macOS only.

## Skills

Before any post-processing task, read the skill that fits it. Each is a folder under
[`skills/`](skills/README.md) with a `SKILL.md`.

| Task | Skill |
|---|---|
| Process, render or redo a deep-sky picture; choose the chain | `skills/deep-sky-processing` |
| Stars, halos, spikes, star colour, dense star fields | `skills/star-rendering` |
| Sky level, gradients, noise reduction, dust, mask edges | `skills/sky-background` |
| Adding or emphasising structure; "is this real?" | `skills/image-fidelity` |
| Checking a picture before showing or submitting it; export | `skills/pre-delivery-review` |
| Running PixInsight or the RC-Astro tools from a script | `skills/pixinsight-automation` |

## Commands

```bash
make bootstrap            # environment and development tools (python3.12)
make test                 # the test suite
make check                # lint, formatting, public-tree check
astro-rsi doctor          # what this machine has for the PixInsight steps
astro-rsi preflight DIR   # verify and measure a set of masters
astro-rsi run DIR --output NEW-FOLDER
astro-rsi gates PICTURE
astro-rsi verify FOLDER
```

## Rules of this tree

- **Sources are read-only, outputs are create-only.** Never overwrite a master, a
  picture or a published folder. A check that could not run is a failure, never a pass.
- **Nothing private in the tree**: no astronomical data or rendered pictures, no
  absolute home paths, no licence material. `make check` enforces it.
- **Never print or log RC-Astro's settings file.** It holds licence keys.
- One PixInsight instance at a time, always a new one (`-n`), never the user's own.
- Tests are lean: one result-level test per behaviour.
- Documentation is English; [`docs/README.zh-CN.md`](docs/README.zh-CN.md) mirrors the
  README and changes with it.
- A rule enters a skill only from a picture its author accepted, a stated acceptance
  criterion, or a jury's finding. See [`CONTRIBUTING.md`](CONTRIBUTING.md).
