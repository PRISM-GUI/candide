"""What a file is made of, as a tree: its classes, functions and variables, or a page's headings."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import NamedTuple

from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range

HEADING = "heading"
_CODE = ("function", "method", "constructor", "operator")  # what is declared inside is theirs alone
_INSIDE_CODE = (*_CODE, "class", "struct", "interface", "enum")
_FENCE = re.compile(r" {0,3}(```+|~~~+)")
_HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(.*)")
_MOST = 5000


class Entry(NamedTuple):
    symbol: Symbol
    parent: int | None  # its index
    last_line: int  # of the whole definition, 0-based


def outline(symbols: Iterable[Symbol]) -> list[Entry]:
    """In the order of the file, each after what holds it; without the variables of functions."""
    entries: list[Entry] = []
    around: list[int] = []
    for symbol in sorted(symbols, key=_starts):
        extent = symbol.extent or symbol.location.range
        while around and not _holds(entries[around[-1]], extent):
            around.pop()
        parent = around[-1] if around else None
        if len(entries) == _MOST:
            break
        if parent is None or entries[parent].symbol.kind not in _CODE or symbol.kind in _INSIDE_CODE:
            around.append(len(entries))
            entries.append(Entry(symbol, parent, extent.end.line))
    return entries


def _starts(symbol: Symbol) -> tuple:
    extent = symbol.extent or symbol.location.range
    return extent.start.line, extent.start.character, -extent.end.line, -extent.end.character


def _holds(entry: Entry, extent: Range) -> bool:
    around = entry.symbol.extent
    return around is not None and _at(extent.end) <= _at(around.end) and _at(extent.start) < _at(around.end)


def _at(position: Position) -> tuple[int, int]:
    return position.line, position.character


def at_line(entries: list[Entry], line: int) -> int | None:
    """The innermost one that holds `line`."""
    holding = [number for number, entry in enumerate(entries) if _first_line(entry) <= line <= entry.last_line]
    return holding[-1] if holding else None


def _first_line(entry: Entry) -> int:
    return (entry.symbol.extent or entry.symbol.location.range).start.line


def headings(path: str, text: str) -> list[Symbol]:
    """Of a Markdown page, each with all that is under it."""
    lines = text.split("\n")
    found = list(_heading_lines(lines))
    symbols = []
    for number, (line, level, title) in enumerate(found):
        end = next((later for later, other, _title in found[number + 1 :] if other <= level), len(lines)) - 1
        name = Location(path, Range(Position(line, 0), Position(line, len(lines[line]))))
        symbols.append(Symbol(title, HEADING, name, extent=Range(Position(line, 0), Position(end, len(lines[end]) + 1))))
    return symbols


def _heading_lines(lines: list[str]) -> Iterable[tuple[int, int, str]]:
    fence = ""
    for number, line in enumerate(lines):
        if fenced := _FENCE.match(line):
            mark = fenced[1]
            if not fence:
                fence = mark
            elif mark.startswith(fence):
                fence = ""
        elif not fence and (heading := _HEADING.match(line)) and (title := _title(heading[2])):
            yield number, len(heading[1]), title


def _title(rest: str) -> str:
    """Without the hashes that close the line, when a blank is before them."""
    title = rest.rstrip()
    bare = title.rstrip("#")
    return bare.rstrip() if not bare or bare[-1] in " \t" else title
