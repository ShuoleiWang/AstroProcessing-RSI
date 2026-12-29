# Skills

Processing experience for deep-sky pictures, written for AI assistants and readable by
people. Each folder is one skill in the [Agent Skills](https://agentskills.io) format: a
`SKILL.md` whose header says when to use it, followed by the rules.

| Skill | Use it for |
|---|---|
| [`deep-sky-processing`](deep-sky-processing/SKILL.md) | The default chain from linear masters to a finished picture, what a finished picture must be, deep galaxy fields, dense star fields, how to iterate with the author. Start here. |
| [`star-rendering`](star-rendering/SKILL.md) | Cores, glows, their shape and their share of the frame, the wide haze of scattered light round bright stars, spikes, colour and size of stars; dense star fields. |
| [`sky-background`](sky-background/SKILL.md) | Sky level, gradient diagnosis, noise reduction without smear, dust and cirrus, dark nebulae in star fields, mask edges. |
| [`image-fidelity`](image-fidelity/SKILL.md) | What processing may add, how to prove a faint structure, the evidence to keep. |
| [`pre-delivery-review`](pre-delivery-review/SKILL.md) | Checks before showing or submitting, blind comparison, what juries mark down, what counts as accepted, export. |
| [`pixinsight-automation`](pixinsight-automation/SKILL.md) | Running PixInsight and the RC-Astro tools from scripts, and their silent pitfalls. |

## Where the rules come from

1. What the author of this project accepts and rejects in a finished picture.
2. The methods behind pictures the author accepted.
3. What juried reviews of those pictures marked down or praised.

A method whose picture is still waiting for a verdict is not here. A rejected method is
here as something to avoid, with what it produced. Where a point is still contested it
was left out: the library is not complete, and it will grow.

"Accepted" is read narrowly. An approval covers the part the author named, and a picture
that was chosen for upload, liked at a glance or simply not commented on does not count.
Where a rule rests on one picture, or on a version the author chose without a word on
the point, the skill says so.

Numbers were measured on filtered monochrome data sampled at about 0.6 to 2.5 arcsec per
pixel. Treat them as starting points and measure again on your own data.

## Using the skills

- **Assistants with project skills.** The skills are linked from `.claude/skills/` and
  `.agents/skills/`, the folders in which Claude Code and Codex look for the skills of a
  repository. Open the assistant in this repository and it finds them.
- **Any other assistant.** [`AGENTS.md`](../AGENTS.md) lists the skills; tell the
  assistant to read the `SKILL.md` that fits the task.
- **In your own projects.** Copy or link a skill folder into your assistant's skills
  folder. The skills do not need this repository's code; where they name `astro-rsi`
  commands, any tool that measures the same thing will do.
