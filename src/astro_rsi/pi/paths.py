"""Reduce the paths in a text to file names.

Text that leaves a session (a step's console tail, a captured value, a conclusion line) names
files, never the folders they lie in.
"""

from __future__ import annotations

import re
from pathlib import Path

# the folders of an absolute or home-relative path: from "/" or "~/" (at the start, or after a
# space, quote, bracket, "=", ":" or ",") to its last "/", any script included. A folder name
# may hold spaces, but not a space followed by "/" or "~/" (that starts the next path), a line
# break, a quote, or a "," or ";" followed by a space
_FOLDERS = re.compile(
    r"""(?<![^\s'"(\[=:,])(?:~/|/(?=[^\s/]))"""
    r"""(?:(?:[^\s'",;/]|[^\S\n](?!~?/)|[,;](?!\s))*/)+"""
)


def scrub_paths(text: str, known: tuple[Path | str, ...] = ()) -> str:
    """``text`` with every absolute path reduced to its file name: the ``known`` paths
    exactly, then the home folder as "~", then the folders of any other path (`_FOLDERS`)."""
    for path in sorted({str(k) for k in known if str(k)}, key=len, reverse=True):
        text = text.replace(path, Path(path).name)
    return _FOLDERS.sub("", text.replace(str(Path.home()), "~"))
