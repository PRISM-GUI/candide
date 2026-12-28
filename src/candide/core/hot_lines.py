"""The lines of the project a profile's time goes to: each sample counts for the innermost line that is the project's own, so what a
library takes counts for the line that called it. In a folded text, `# line PATH:LINE WEIGHT` beside the stacks."""

from __future__ import annotations

import os
import pathlib
import re
import struct
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from typing import NamedTuple

MARK = "# line "
MOST_PLACES = 5_000  # the hottest: of a large program each takes a while to find
_LINE = re.compile(re.escape(MARK) + r"(.+):(\d{1,9}) (\d{1,15})", re.ASCII)
_PLACE = re.compile(r"(.+):(\d+)(?: \(discriminator \d+\))?", re.ASCII)
_SEGMENT = {1: (struct.Struct("<16xHHIIIIIHHH"), struct.Struct("<8I")), 2: (struct.Struct("<16xHHIQQQIHHH"), struct.Struct("<IIQQQQQQ"))}
_LOADED = 1  # PT_LOAD


class Line(NamedTuple):
    path: str
    line: int  # from 1
    own: float
    text: str = ""  # of the code there, when it was looked up


def written(lines: Counter[tuple[str, int]]) -> str:
    return "".join(f"{MARK}{path}:{line} {weight}\n" for (path, line), weight in lines.most_common() if "\n" not in path)


def split(text: str) -> tuple[str, str]:
    """A folded text without its lines of code, and these alone."""
    kept = {True: [], False: []}
    for line in text.splitlines(keepends=True):
        kept[line.startswith(MARK)].append(line)
    return "".join(kept[False]), "".join(kept[True])


def read(text: str, per_unit: float) -> tuple[Line, ...]:
    """The hottest first."""
    found: dict[tuple[str, int], float] = defaultdict(float)
    for line in text.splitlines():
        if line.startswith(MARK) and (said := _LINE.fullmatch(line)):
            found[said[1], int(said[2])] += int(said[3]) / per_unit
    return tuple(sorted((Line(path, line, own) for (path, line), own in found.items()), key=lambda each: (-each.own, each.path, each.line)))


def loaded_at(binary: pathlib.Path) -> Callable[[int], int | None]:
    """Of an ELF file: the address of the byte at an offset in it, as addr2line wants it. It answers None for any other file."""
    try:
        with open(binary, "rb") as file:
            start = file.read(64)
            header, entry = _SEGMENT[start[4]] if start[:4] == b"\x7fELF" and start[5] == 1 else _SEGMENT[0]  # KeyError: none is read
            fields = header.unpack_from(start)
            table, step, count = fields[4], fields[8], fields[9]
            file.seek(table)
            rows = [entry.unpack_from(file.read(step)) for _ in range(count)]
    except (OSError, struct.error, KeyError, IndexError, OverflowError, ValueError):
        return lambda _offset: None
    # In 32 bits the flags come after the sizes: type, offset, address, physical, size in the file.
    segments = [(row[1], row[2], row[4]) if entry.size == 32 else (row[2], row[3], row[5]) for row in rows if row[0] == _LOADED]
    return lambda offset: next((offset - begins + address for begins, address, size in segments if begins <= offset < begins + size), None)


def places(said: Iterable[str]) -> dict[int, list[tuple[str, int]]]:
    """What `addr2line -a -i` answers: for each address its line, then those of the functions it was put into."""
    found: dict[int, list[tuple[str, int]]] = {}
    chain: list[tuple[str, int]] = []
    for line in said:
        if line.startswith("0x"):
            chain = found.setdefault(int(line, 16), [])
        elif (place := _PLACE.fullmatch(line)) and place[1] != "??" and int(place[2]) > 0:
            chain.append((os.path.normpath(place[1]), int(place[2])))
    return found
