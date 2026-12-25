"""block: boxes in a grid whose columns the text says, in groups, with arrows between them."""

import re
from dataclasses import dataclass, field

from candide.core.mermaid.builder import Builder, is_looks
from candide.core.mermaid.flowchart import ARROW, arrow_label, drawn_line
from candide.core.mermaid.model import Blocks, Cell, CellLink
from candide.core.mermaid.text import bare_lines, shape_label, shape_pattern, short_label

HEADER = re.compile(r"^block(?:-beta)?$")
MOST_BLOCKS, MOST_COLUMNS, MOST_DEPTH, MOST_LINKS = 100, 24, 6, 200
_ID = r"\w+(?:[-.]\w+)*"
_SPAN = r"(?::(?P<span>\d{1,3})(?!\w))?"
_COLUMNS = re.compile(r"^columns\s+(?P<columns>\d{1,3}|auto)(?=\s|$)")
_GROUP = re.compile(rf"^block(?::(?P<id>{_ID})(?P<shape>{shape_pattern()})?{_SPAN})?$")
_SPACE = re.compile(rf"space{_SPAN}(?=\s|$)")
_BLOCK = re.compile(rf'(?P<id>{_ID})(?:<\["(?P<arrow>[^"]*)"\]>\((?P<ways>[a-z, ]*)\)|(?P<shape>{shape_pattern()}))?{_SPAN}(?::::[\w-]+)?')
_BLANK = re.compile(r"\s+")
_WAYS = {"right": ("right",), "left": ("left",), "up": ("up",), "down": ("down",), "x": ("left", "right"), "y": ("up", "down")}


@dataclass
class _Group:
    line: int
    id: str = ""
    label: str = ""
    span: int = 1
    columns: int = 0
    cells: list[Cell] = field(default_factory=list)

    def cell(self) -> Cell:
        return Cell(self.id, self.label, self.span, "group", columns=self.columns, cells=tuple(self.cells))


@dataclass
class _Reading:
    open: list[_Group]
    names: set[str] = field(default_factory=set)
    links: list[CellLink] = field(default_factory=list)
    count: int = 0

    def add(self, cell: Cell) -> None:
        """Once: a later mention of a block does not move it."""
        if cell.id not in self.names:
            self.keep(cell)

    def keep(self, cell: Cell) -> None:
        if self.count == MOST_BLOCKS:
            raise ValueError(f"a block diagram has at most {MOST_BLOCKS} blocks")
        self.count += 1
        self.names |= {cell.id} - {""}
        self.open[-1].cells.append(cell)


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    reading = _Reading([_Group(lines[0][0])])
    for line, stmt in bare_lines(lines[1:]):
        try:
            _read_line(reading, stmt, line)
        except ValueError as error:
            b.error(line, str(error))
            if reading.count == MOST_BLOCKS:
                break
    if not b.errors:
        for group in reading.open[1:]:
            b.error(group.line, 'this block is never closed with "end"')
        if not reading.names:
            b.error(lines[0][0], "nothing to draw: a block diagram needs blocks such as a b c")
    b.chart = Blocks(reading.open[0].cell(), tuple(reading.links))


def _read_line(reading: _Reading, stmt: str, line: int) -> None:
    if is_looks(stmt) or stmt.startswith("class "):
        return
    if m := _COLUMNS.match(stmt):
        reading.open[-1].columns = _columns(m["columns"])
        stmt = stmt[m.end() :].strip()
    if stmt == "end":
        _close(reading)
    elif m := _GROUP.match(stmt):
        _open(reading, m, line)
    elif stmt:
        _read_blocks(reading, stmt)


def _columns(said: str) -> int:
    if said != "auto" and not 1 <= int(said) <= MOST_COLUMNS:
        raise ValueError(f"a block has 1 to {MOST_COLUMNS} columns")
    return 0 if said == "auto" else int(said)


def _open(reading: _Reading, m: re.Match, line: int) -> None:
    if len(reading.open) > MOST_DEPTH:
        raise ValueError(f"a block is at most {MOST_DEPTH} deep in others")
    reading.open.append(_Group(line, m["id"] or "", short_label(shape_label(m["shape"])) if m["shape"] else "", int(m["span"] or 1)))
    if m["id"] in reading.names:
        raise ValueError(f"there is a block {short_label(m['id'])!r} already")
    reading.names |= {m["id"]} - {None}


def _close(reading: _Reading) -> None:
    if len(reading.open) == 1:
        raise ValueError('"end" without a matching "block"')
    group = reading.open.pop()
    reading.keep(group.cell())


def _read_blocks(reading: _Reading, stmt: str) -> None:
    """`a b:2 space c["C"] --> d`: blocks one after the other, and arrows between them."""
    at, last, arrow = 0, "", None
    while at < len(stmt):
        if arrow is None and (m := _SPACE.match(stmt, at)):
            reading.add(Cell("", "", int(m["span"] or 1), "space"))
            last = ""
        elif m := _BLOCK.match(stmt, at):
            reading.add(_block(m))
            if arrow:
                _link(reading, last, m["id"], arrow)
            last = m["id"]
        else:
            raise _unread(stmt)
        at = m.end()
        arrow = ARROW.match(stmt, at) if last else None
        if after := arrow or _BLANK.match(stmt, at):
            at = after.end()
        elif at < len(stmt):
            raise _unread(stmt)
    if arrow:
        raise _unread(stmt)


def _unread(stmt: str) -> ValueError:
    return ValueError(f"cannot read this line: {short_label(stmt)!r}")


def _block(m: re.Match) -> Cell:
    span = int(m["span"] or 1)
    if m["arrow"] is not None:
        ways = [way.strip() for way in m["ways"].split(",")]
        if not all(way in _WAYS for way in ways):
            raise ValueError(f"a block's arrow goes {', '.join(_WAYS)}")
        return Cell(m["id"], short_label(m["arrow"]), span, "arrow", tuple(end for way in ways for end in _WAYS[way]))
    label = short_label(shape_label(m["shape"])) if m["shape"] else m["id"][:200]
    return Cell(m["id"], label, span, _drawn_as(m["shape"] or "["))


def _drawn_as(shape: str) -> str:
    if shape.startswith("{") and not shape.startswith("{{"):
        return "diamond"
    return "round" if shape.startswith(("(", "[(")) else "box"


def _link(reading: _Reading, source: str, target: str, arrow: re.Match) -> None:
    if len(reading.links) == MOST_LINKS:
        raise ValueError(f"a block diagram has at most {MOST_LINKS} arrows")
    drawn = drawn_line(arrow)
    if not drawn.startswith("~"):
        style = "dashed" if "." in drawn else "thick" if drawn[0] == "=" else "solid"
        reading.links.append(CellLink(source, target, arrow_label(arrow), style, drawn[-1] in ">ox", bool(arrow["tail"])))
