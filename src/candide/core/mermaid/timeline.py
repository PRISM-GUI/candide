"""timeline: a card for each period, what happened then under its name, and a frame around each section."""

import re

from candide.core.mermaid.builder import DIRECTIONS, Builder, is_looks
from candide.core.mermaid.text import card_lines, one_line, without_end

HEADER = re.compile(r"^timeline(?:\s+(?P<dir>LR|TD))?$")
_EVENTS = re.compile(r":(?=\s|$)")  # not the one of an address
_SECTION = re.compile(r"^section\s+(?P<title>\S.*)$")


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    way = HEADER.match(lines[0][1])["dir"]
    b.direction = DIRECTIONS[way] if way else b.direction
    for line, raw in lines[1:]:
        stmt = without_end(raw.strip())
        if not stmt or is_looks(stmt):
            continue
        if section := _SECTION.match(stmt):
            b.open_groups.clear()  # sections do not nest
            b.open_group(f"s{len(b.groups) + 1}", one_line(section["title"]), line)
        else:
            _read_period(b, stmt, line)
    if not b.boxes and not b.errors:
        b.error(lines[0][0], "nothing to draw: a timeline needs lines such as 2004 : what happened")


def _read_period(b: Builder, stmt: str, line: int) -> None:
    """`2004 : one : another`, or `: another` for the period above."""
    period, *events = (part.strip() for part in _EVENTS.split(stmt))
    last = f"p{len(b.boxes)}"
    if period:
        id = f"p{len(b.boxes) + 1}"
        b.mention(id, line, period)
        if last in b.boxes:
            b.connect(last, id, line, head="none")
        last = id
    elif last not in b.boxes:
        b.error(line, "what happened comes after a period: 2004 : what happened")
        return
    b.boxes[last]["members"] += [part for event in events if event for part in card_lines(one_line(event))]
