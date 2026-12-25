"""Which files have their long lines go on in the next row."""

from __future__ import annotations

from pathlib import PurePosixPath

_PROSE = {".md", ".markdown", ".txt", ".rst", ".adoc", ".tex"}
_NOT_PROSE = ("cmakelists.txt", "requirements")  # .txt files with a line for each thing
_PROSE_NAMES = {"readme", "license", "licence", "copying", "authors", "changelog", "news", "todo"}


def wraps(path: str, setting: str) -> bool:
    """`setting`: "prose", "always" or "never"."""
    name = PurePosixPath(path.lower())
    prose = name.name in _PROSE_NAMES or (name.suffix in _PROSE and not name.name.startswith(_NOT_PROSE))
    return setting == "always" or (setting == "prose" and prose)
