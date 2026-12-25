"""treemap: names inside others by their indentation, and a number for those that hold none."""

import re
from dataclasses import dataclass, field

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.charts import number_in
from candide.core.mermaid.model import Tile, Treemap
from candide.core.mermaid.settings import is_on, setting, title_above
from candide.core.mermaid.text import is_aside, short_label, without_end

HEADER = re.compile(r"^treemap(?:-beta)?$")
MOST_TILES, MOST_DEPTH = 200, 8
_TILE = re.compile(r"""^(?P<name>"[^"]*+"|'[^']*+')\s*+(?:(?::(?!::)|,)\s*+(?P<value>[^\s:]++))?+\s*+(?::::[\w-]++)?+$""")


@dataclass
class _Open:
    indent: int
    name: str = ""
    value: float = 0.0
    parts: list["_Open"] = field(default_factory=list)

    def tile(self) -> Tile:
        return Tile(self.name, self.value, tuple(part.tile() for part in self.parts))

    def total(self) -> float:
        return self.value + sum(part.total() for part in self.parts)


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, open, count = short_label(title_above(b.settings)), [_Open(-1)], 0
    for line, raw in lines[1:]:
        stmt = without_end(raw.strip())
        if not stmt or is_aside(stmt) or stmt.startswith("classDef "):
            continue
        if stmt.startswith("title "):
            title = short_label(stmt.removeprefix("title"))
            continue
        count += 1
        if count > MOST_TILES:
            b.error(line, f"a treemap has at most {MOST_TILES} names")
            break
        try:
            _add(open, _tile(stmt, len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())))
        except ValueError as error:
            b.error(line, str(error))
    if not b.errors and not open[0].total():
        b.error(lines[0][0], 'nothing to draw: a treemap needs lines such as "Docs": 12')
    b.chart = Treemap(title, open[0].tile().parts, setting(b.settings, "valueFormat"), is_on(b.settings, "showValues"))


def _tile(stmt: str, indent: int) -> _Open:
    m = _TILE.match(stmt)
    value = number_in(re.sub("[,_]", "", m["value"])) if m and m["value"] else 0.0
    if m is None or value is None:
        raise ValueError(f'cannot read this line: {short_label(stmt)!r}; it goes as in "Docs" or "Docs": 12')
    if value < 0:
        raise ValueError("a part cannot be less than 0")
    return _Open(indent, short_label(m["name"].strip("'")), value)


def _add(open: list[_Open], tile: _Open) -> None:
    """In the last one with a smaller indentation."""
    while open[-1].indent >= tile.indent:
        open.pop()
    if len(open) > MOST_DEPTH:
        raise ValueError(f"a treemap is at most {MOST_DEPTH} deep")
    if open[-1].value:
        raise ValueError(f"{open[-1].name!r} has a number: it cannot hold others")
    open[-1].parts.append(tile)
    open.append(tile)
