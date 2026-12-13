# Contributing

AstroProcessing-RSI is in early alpha. The public surface is small on purpose
and will change; issues and pull requests are welcome.

## Set up

```bash
make bootstrap   # Python 3.12 environment with the package and its development tools
make test        # the test suite; needs neither PixInsight nor a network
make check       # lint, formatting and the public-tree check
```

The tests replace PixInsight with a stand-in executable they write themselves (a
shell script that leaves what a real instance would), so they run on any Mac.
Anything that changes how a real PixInsight is driven must also be run against a real
one; say in the pull request which version and build.

## Ground rules

1. **Sources are read-only, outputs are create-only.** Nothing overwrites a file
   that exists, and nothing writes into a folder it was given to read.
2. **Fail closed.** A check that could not run is a failure, never a pass. A gate
   that could not measure reports `NOT_MEASURED` with the reason.
3. **Gates measure, authors approve.** A gate reports a number and, when a range
   was given, whether the number lies outside it. It never decides taste and never
   calls a picture good.
4. **Every PixInsight parameter is explicit.** A step builder sets every parameter
   the result depends on, so nothing is left to what PixInsight remembers from its
   last use. A builder is listed in `src/astro_rsi/pi/verified.json` only after
   it ran on a real PixInsight; the entry says what was measured of its result, or
   that nothing was.
5. **Nothing private in the tree.** No pictures, no astronomical data, no absolute
   home paths, no licence material. `make check` enforces it.
6. **Claims come with measurements.** "Faster", "sharper" or "cleaner" in a pull
   request is followed by the number, how it was measured and on what.

## Style

- `ruff format` and `ruff check` (line length 100) must pass.
- Each module starts with a docstring that says what it is for. Public functions
  say what they do or return in a sentence or two. Comments explain why, and keep
  the measured fact behind a constant or a workaround.
- Commit subjects follow [Conventional Commits](https://www.conventionalcommits.org/)
  (`feat:`, `fix:`, `docs:`, ...). One change per pull request.

## Adding a gate

1. Add `src/astro_rsi/gates/<name>.py` with one function registered by
   `@register("<name>", ids=(...))` that takes a `DisplayImage` and returns one
   `Measure` per result id. Lengths that describe the sky are given at the reference
   pixel scale and converted with `image.px(...)`, so the gate works at any sampling.
2. Add the module to `GATE_MODULES` in `gates/__init__.py`, at its place in the
   order.
3. Document it in the module docstring and in [docs/gates.md](docs/gates.md): the
   defect, each result id with its unit, the pixels it uses, and when it cannot
   measure.
4. Test it on synthetic pictures: one without the defect, one with it, and one it
   must refuse to measure.

## Adding a step builder

1. Add a function to `src/astro_rsi/pi/steps.py` that returns a `PiStep` with
   every parameter of the process set, and add the process to `PROCESSES` there.
2. Add the module that holds the process to the lists in `pi/doctor.py`, so `doctor`
   can say whether a machine has it.
3. Run it on a real PixInsight, measure the result against what the process should
   compute, and record that in `pi/verified.json`. `astro-rsi doctor` lists the
   builders that have no entry for the installed version.

## Adding to a skill

The skills under `skills/` hold processing experience for AI assistants.

- A rule enters a skill only from a picture its author accepted, an acceptance
  criterion its author stated, or a finding of a juried review. A method whose picture
  is still waiting for a verdict stays out; a rejected method goes in as something to
  avoid, with what it produced.
- Write the rule, what goes wrong without it, and how to check it. State it without a
  target's name, and give numbers with the conditions they were measured under.
- No target names, positions, equipment or quoted verdicts.
- A new skill is a folder with a `SKILL.md` in the Agent Skills format, a row in
  `skills/README.md` and in `AGENTS.md`, and a link from `.claude/skills/` and
  `.agents/skills/`. `tests/test_skills.py` checks all of that.
