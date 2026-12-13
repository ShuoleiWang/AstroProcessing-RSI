"""The skill library keeps the Agent Skills format and every assistant can find it."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
LINKED_FROM = (".claude/skills", ".agents/skills")


def test_every_skill_is_well_formed_linked_and_listed():
    folders = sorted(p for p in SKILLS.iterdir() if p.is_dir())
    assert folders
    index = (SKILLS / "README.md").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    names = {folder.name for folder in folders}

    for folder in folders:
        lines = (folder / "SKILL.md").read_text(encoding="utf-8").splitlines()
        assert lines[0] == "---" and len(lines) < 500, folder.name
        header = dict(line.split(": ", 1) for line in lines[1 : lines.index("---", 1)])

        assert set(header) == {"name", "description"}, folder.name
        assert header["name"] == folder.name and NAME.fullmatch(folder.name)
        assert len(folder.name) <= 64 and 1 <= len(header["description"]) <= 1024
        # a plain YAML value must not hold a colon followed by a space
        assert ": " not in header["description"], folder.name

        body = "\n".join(lines)
        assert set(re.findall(r"see `([a-z-]+)`", body, re.IGNORECASE)) <= names, folder.name
        assert f"({folder.name}/SKILL.md)" in index and f"skills/{folder.name}`" in agents
        for place in LINKED_FROM:
            link = ROOT / place / folder.name
            assert link.is_symlink() and link.resolve() == folder, f"{place}/{folder.name}"
