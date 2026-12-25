"""packet: the fields of a message, bit by bit."""

import re

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Bits, Packet
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^packet(?:-beta)?$")
MOST_BITS = 2048
_FIELD = re.compile(r"""^(?:(\d{1,6})(?:\s{0,9}-\s{0,9}(\d{1,6}))?|\+(\d{1,6}))\s{0,9}:\s{0,9}("[^"]*"|'[^']*')$""", re.ASCII)


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, fields = "", []
    for line, stmt in bare_lines(lines[1:]):
        word, _, rest = stmt.partition(" ")
        if is_aside(stmt):
            continue
        if word == "title":
            title = short_label(rest)
        elif m := _FIELD.match(stmt):
            _read_field(b, fields, m, line)
        else:
            b.error(line, f'cannot read this line: {stmt!r}; a field goes as in 0-15: "Source port"')
    if not fields and not b.errors:
        b.error(lines[0][0], 'nothing to draw: a packet needs fields such as 0-15: "Source port"')
    b.chart = Packet(title, tuple(fields))


def _read_field(b: Builder, fields: list[Bits], m: re.Match, line: int) -> None:
    after = fields[-1].last + 1 if fields else 0
    first = after if m[3] else int(m[1])
    last = after + int(m[3]) - 1 if m[3] else int(m[2] or m[1])
    if first != after:
        b.error(line, f"this field starts at bit {first}, and the one before it ends at {after - 1}" if fields else "the first field starts at bit 0")
    elif last < first:
        b.error(line, "a field has at least one bit")
    elif last >= MOST_BITS:
        b.error(line, f"a packet has at most {MOST_BITS} bits")
    else:
        fields.append(Bits(short_label(m[4][1:-1]), first, last))
