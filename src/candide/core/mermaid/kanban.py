"""kanban: columns of cards, told by how far each line is from the left."""

import re

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Card, Column, Kanban
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^kanban$")
MOST_COLUMNS, MOST_CARDS = 10, 200
_NOTE = re.compile(r"""\b(ticket|assigned|priority)\s{0,9}:\s{0,9}("[^"]*"|'[^']*'|[^,}'"]*)""")


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    columns: list[tuple[str, list[Card]]] = []
    edge = None  # how far from the left the columns are
    for line, raw in lines[1:]:
        if not bare_lines([(line, raw)]) or is_aside(raw.strip()):
            continue
        depth = len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())
        edge = depth if edge is None else edge
        card = _card(raw.strip())
        if depth <= edge:
            columns.append((card.title, []))
        else:
            columns[-1][1].append(card)
        if len(columns) > MOST_COLUMNS or sum(len(cards) for _title, cards in columns) > MOST_CARDS:
            b.error(line, f"a kanban has at most {MOST_COLUMNS} columns and {MOST_CARDS} cards")
            break
    if not columns:
        b.error(lines[0][0], "nothing to draw: a kanban needs columns, and their cards further from the left")
    b.chart = Kanban(tuple(Column(title, tuple(cards)) for title, cards in columns))


def _card(stmt: str) -> Card:
    """`id[Its title]@{ assigned: Me }`, `[Its title]` or the title alone."""
    named, _, more = stmt.partition("@{")
    named = named.strip()
    start = named.find("[")
    title = named[start + 1 : -1] if start >= 0 and named.endswith("]") else named
    return Card(short_label(title), tuple(short_label(value.strip(" '\"")) for _word, value in _NOTE.findall(more) if value.strip(" '\"")))
