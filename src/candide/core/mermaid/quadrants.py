"""quadrantChart: points on a square cut in four, each part with its name."""

import re

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.charts import number_in
from candide.core.mermaid.model import Point, Quadrants
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^quadrantChart$")
MOST_POINTS = 200
_PLACE = re.compile(r"\[([^\[\],]*),([^\[\],]*)\]")
_CLASS = re.compile(r":::[\w-]*$")


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, ends, names, points = "", {"x-axis": ("", ""), "y-axis": ("", "")}, ["", "", "", ""], []
    for line, stmt in bare_lines(lines[1:]):
        word, _, rest = stmt.partition(" ")
        if is_aside(stmt) or word == "classDef":
            continue
        if word == "title":
            title = short_label(rest)
        elif word in ends:
            low, _, high = rest.partition("-->")
            ends[word] = short_label(low), short_label(high)
        elif word in ("quadrant-1", "quadrant-2", "quadrant-3", "quadrant-4"):
            names[int(word[-1]) - 1] = short_label(rest)
        else:
            _read_point(b, points, stmt, line)
    if not points and not any(names) and not b.errors:
        b.error(lines[0][0], "nothing to draw: a quadrantChart needs names such as quadrant-1 Do it, or points such as A: [0.3, 0.6]")
    b.chart = Quadrants(title, ends["x-axis"], ends["y-axis"], tuple(names), tuple(points))


def _read_point(b: Builder, points: list[Point], stmt: str, line: int) -> None:
    name, colon, place = stmt.rpartition(": [") if ": [" in stmt else stmt.partition(":[")
    m = _PLACE.match("[" + place) if colon else None  # what follows it only says its looks
    x, y = (number_in(m[1].strip()), number_in(m[2].strip())) if m else (None, None)
    if m is None or not name.strip():
        b.error(line, f"cannot read this line: {stmt!r}; a point goes as in A: [0.3, 0.6]")
    elif x is None or y is None or not (0 <= x <= 1 and 0 <= y <= 1):
        b.error(line, "a point lies between 0 and 1 on both axes, as in A: [0.3, 0.6]")
    elif len(points) == MOST_POINTS:
        b.error(line, f"a quadrantChart has at most {MOST_POINTS} points")
    else:
        points.append(Point(short_label(_CLASS.sub("", name.strip())), x, y))
