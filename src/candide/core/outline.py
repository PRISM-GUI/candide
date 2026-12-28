"""What a file is made of, as a tree: its classes, functions and variables, or a page's headings."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import NamedTuple

from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range, utf16_length

HEADING = "heading"
_CODE = ("function", "method", "constructor", "operator")  # what is declared inside is theirs alone
_INSIDE_CODE = (*_CODE, "class", "struct", "interface", "enum")
_FENCE = re.compile(r" {0,3}(```+|~~~+)")
_HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(.*)")
_LEVELS = ("part", "chapter", "section", "subsection", "subsubsection", "paragraph", "subparagraph")
_SECTION = re.compile(r"[ \t]*\\(%s)\*?[ \t]*(?:\[[^\]]*\][ \t]*)?\{" % "|".join(_LEVELS))
_AS_TYPED = re.compile(r"[ \t]*\\begin\{(verbatim\*?|lstlisting|minted|comment)\}")
_BRACE = re.compile(r"\\.|[{}]")
_RULE = re.compile(r"""([!-/:-@\[-`{-~])\1*[ \t]*$""")  # one sign, repeated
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
    return _with_what_is_under(path, lines, list(_heading_lines(lines)))


def sections(path: str, text: str) -> list[Symbol]:
    """Of a LaTeX paper, as headings."""
    lines = text.split("\n")
    return _with_what_is_under(path, lines, list(_section_lines(lines)))


def titles(path: str, text: str) -> list[Symbol]:
    """Of a reStructuredText page, as headings."""
    lines = text.split("\n")
    return _with_what_is_under(path, lines, list(_title_lines(lines)))


def _with_what_is_under(path: str, lines: list[str], found: list[tuple[int, int, str]]) -> list[Symbol]:
    symbols = []
    for number, (line, level, title) in enumerate(found):
        end = next((later for later, other, _title in found[number + 1 :] if other <= level), len(lines)) - 1
        name = Location(path, Range(Position(line, 0), Position(line, utf16_length(lines[line]))))
        symbols.append(Symbol(title, HEADING, name, extent=Range(Position(line, 0), Position(end, utf16_length(lines[end]) + 1))))
    return symbols


def _heading_lines(lines: list[str]) -> Iterable[tuple[int, int, str]]:
    fence = ""
    for number, line in enumerate(lines):
        if fenced := _FENCE.match(line):
            if not fence:
                fence = fenced[1]
            elif _closes_fence(line, fence):
                fence = ""
        elif not fence and (heading := _HEADING.match(line)) and (title := _title(heading[2])):
            yield number, len(heading[1]), title


def _closes_fence(line: str, fence: str) -> bool:
    """Of the sign that opened it, at least as long, and with nothing else on the line."""
    fenced = _FENCE.match(line)
    return fenced is not None and fenced[1][0] == fence[0] and len(fenced[1]) >= len(fence) and not line[fenced.end() :].strip(" \t")


def _title_lines(lines: list[str]) -> Iterable[tuple[int, int, str]]:
    """A title has a line of one sign below it, and may have the same above; which sign counts for more is the order they come in."""
    levels: list[tuple[str, bool]] = []
    after = 0  # what is before belongs to the title found last
    for number in range(len(lines) - 1):
        title, below = lines[number].strip(), lines[number + 1].rstrip()
        if number < after or not title or not _RULE.match(below) or _RULE.match(title) or len(below) < min(len(title), 4):
            continue
        is_boxed = number > after and lines[number - 1].rstrip() == below
        if not is_boxed and (lines[number][0].isspace() or (number and lines[number - 1].strip())):
            continue
        if (look := (below[0], is_boxed)) not in levels:
            levels.append(look)
        yield number, levels.index(look), title
        after = number + 2


def _section_lines(lines: list[str]) -> Iterable[tuple[int, int, str]]:
    as_typed = ""
    for number, line in enumerate(lines):
        if as_typed:
            as_typed = "" if f"\\end{{{as_typed}}}" in line else as_typed
        elif begun := _AS_TYPED.match(line):
            as_typed = begun[1]
        elif section := _SECTION.match(line):
            yield number, _LEVELS.index(section[1]), _in_braces(line[section.end() :]) or section[1]


def _in_braces(rest: str) -> str:
    """Up to the brace that closes the title, or to the end of the line."""
    depth = 1
    for at, brace in ((found.start(), found[0]) for found in _BRACE.finditer(rest)):
        depth += {"{": 1, "}": -1}.get(brace, 0)
        if depth == 0:
            return rest[:at].strip()
    return rest.strip()


def _title(rest: str) -> str:
    """Without the hashes that close the line, when a blank is before them."""
    title = rest.rstrip()
    bare = title.rstrip("#")
    return bare.rstrip() if not bare or bare[-1] in " \t" else title
