"""mindmap: a tree told by the indent of its lines."""

import re

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.text import MINDMAP_SHAPES, shape_label, shape_pattern, text

HEADER = re.compile(r"^mindmap$")
_SHAPED = re.compile(rf"^[^\[({{)>]*?(?P<shape>{shape_pattern(MINDMAP_SHAPES)})$", re.DOTALL)
_LOOKS = ("%%", "::icon", ":::")


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: those after the header, numbered, with their indent."""
    above: list[tuple[int, str]] = []  # the line's ancestors: their indent and box
    for line, raw in lines:
        stmt = raw.strip()
        if not stmt or stmt.startswith(_LOOKS):
            continue
        indent = len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())
        while above and above[-1][0] >= indent:
            above.pop()
        shaped = _SHAPED.match(stmt)
        id = f"n{len(b.boxes) + 1}"
        b.mention(id, line, shape_label(shaped["shape"], MINDMAP_SHAPES) if shaped else text(stmt))
        if above:
            b.connect(above[-1][1], id, line, head="none")
        above.append((indent, id))
