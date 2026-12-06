"""Fail when the tree holds something that must stay private."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN = [
    (re.compile(r"/Users/[A-Za-z0-9_.-]+/"), "absolute home path"),
    (re.compile(r"[A-Za-z]:\\Users\\"), "absolute home path"),
    (re.compile(r"rc-astro\.cfg\s*[:=]\s*\S+"), "licence material"),
]
BINARY = {".fits", ".fit", ".xisf", ".tif", ".tiff", ".npy", ".png", ".jpg", ".jpeg"}


SKIPPED_DIRS = {".git", ".venv", "build", "dist", "__pycache__", ".pytest_cache", ".ruff_cache"}


def tracked_or_new(root: Path) -> list[Path]:
    """The files git tracks or would add; outside a git checkout, every file of the tree
    except environments, caches and build output."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return [
            path
            for path in sorted(root.rglob("*"))
            if path.is_file()
            and not SKIPPED_DIRS.intersection(path.relative_to(root).parts)
            and not any(part.endswith(".egg-info") for part in path.relative_to(root).parts)
        ]
    return [root / line for line in out if line]


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else ".").resolve()
    problems: list[str] = []
    for path in tracked_or_new(root):
        rel = path.relative_to(root)
        if path.suffix.lower() in BINARY:
            problems.append(f"{rel}: image or result file in the tree")
            continue
        if not path.is_file() or rel.as_posix() == "scripts/check_public_tree.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{rel}: binary file in the tree")
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for pattern, what in FORBIDDEN:
                if pattern.search(line):
                    problems.append(f"{rel}:{number}: {what}")
    for problem in problems:
        print(problem)
    print(f"public tree: {'FAIL' if problems else 'OK'} ({len(problems)} problems)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
