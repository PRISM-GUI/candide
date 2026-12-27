"""What Zephyr says when a program cannot be set up: at the line of the configuration (`prj.conf`) or of the overlay of the
devicetree, where CMake only names the call that failed."""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable, Iterator, Sequence
from typing import NamedTuple

_GAVE_UP = "error: Aborting due to Kconfig warnings"
_AT = re.compile(r"(?P<file>(?:[A-Za-z]:)?[^:]+):(?P<line>\d+): warning: (?P<said>.+)")
_OF_AN_OPTION = re.compile(r"warning: (?P<said>.*?\b(?P<option>[A-Z0-9_]+) \(defined at [^)]*\).*)")
_DEFINED = re.compile(r" \(defined at [^)]*\)")
_CONFIGURATION = re.compile(r"(?:Loaded|Merged) configuration '(?P<file>.+)'")
_TREE = re.compile(r"devicetree error: (?:(?P<file>(?:[A-Za-z]:)?[^:]+):(?P<line>\d+) \(column (?P<column>\d+)\): )?(?P<said>.+)")
_OVERLAY = re.compile(r"(?:-- )?Found devicetree overlay: (?P<file>.+)")
_NAMED = re.compile(r"'([^']+)'")


class Mistake(NamedTuple):
    file: str  # as Zephyr writes it
    line: int  # from 1
    column: int
    said: str


def is_said(line: str) -> bool:
    return line.startswith((_GAVE_UP, "devicetree error: "))


def mistakes(lines: Sequence[str], text_of: Callable[[str], str]) -> Iterator[Mistake]:
    """`text_of`: what is in a file that Zephyr names, "" for one that is not the project's."""
    if any(line.startswith(_GAVE_UP) for line in lines):
        yield from options_not_taken(lines, text_of)
    overlays = [match["file"] for match in map(_OVERLAY.match, lines) if match]
    for match in filter(None, map(_TREE.match, lines)):
        if match["file"]:
            yield Mistake(match["file"], int(match["line"]), int(match["column"]), match["said"])
        else:
            yield from _where(overlays, text_of, _NAMED.findall(match["said"]), match["said"])


def has_read_options(lines: Sequence[str]) -> bool:
    return any(line.startswith("Kconfig header saved to ") for line in lines)


def options_not_taken(lines: Sequence[str], text_of: Callable[[str], str]) -> Iterator[Mistake]:
    """Zephyr goes on without an option whose needs are not met, and only says so among everything else."""
    files = [match["file"] for match in map(_CONFIGURATION.match, lines) if match]
    for line in _paragraphs(lines):
        if match := _AT.match(line):
            yield Mistake(match["file"], int(match["line"]), 0, match["said"])
        elif match := _OF_AN_OPTION.match(line):
            yield from _where(files, text_of, [f"CONFIG_{match['option']}"], _DEFINED.sub("", match["said"]).partition(" See http")[0])


def _paragraphs(lines: Sequence[str]) -> Iterator[str]:
    """Zephyr cuts its longer sentences to fit a terminal."""
    return (" ".join(group) for filled, group in itertools.groupby(lines, bool) if filled)


def _where(files: Sequence[str], text_of: Callable[[str], str], words: Sequence[str], said: str) -> Iterator[Mistake]:
    """The last line that has one of these words: it is the one that counts."""
    for file in reversed(files):
        texts = text_of(file).splitlines()
        for number in range(len(texts), 0, -1):
            if any(re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", texts[number - 1]) for word in words):
                yield Mistake(file, number, 0, said)
                return
