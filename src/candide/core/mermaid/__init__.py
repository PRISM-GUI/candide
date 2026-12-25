"""A reader for the Mermaid diagrams agents draw for Candide: flowcharts, class, state, entity and requirement
diagrams, C4 models, mindmaps, timelines, sequence diagrams and charts (a gantt, a git graph or an architecture among them), each in a module of its own. Lines that only change the looks are ignored."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from candide.core.mermaid import (
    architecture, blocks, c4, charts, classes, entities, flowchart, gantt, git_graph, journey, kanban, mindmap, packet, quadrants, radar, requirements,
    sankey, sequence, states, timeline, treemap,
)
from candide.core.mermaid.builder import DIRECTIONS, Builder
from candide.core.mermaid.model import AnyChart, Arrow, Box, Chart, Group, Parsed, ParseError, Series, Step
from candide.core.mermaid.text import CARD_LINES, card_lines, is_identifier, statements, without_end

__all__ = [
    "CARD_LINES", "AnyChart", "Arrow", "Block", "Box", "Chart", "Group", "ParseError", "Parsed", "Series", "Step", "block_index_at", "card_lines",
    "is_identifier", "mermaid_blocks", "parse",
]


@dataclass(frozen=True)
class Block:
    first_line: int  # 1-based line of the block's first text line in the Markdown file
    text: str


@dataclass(frozen=True)
class _Type:
    kind: str
    header: re.Pattern
    read: Callable[[Builder, str, int], bool]
    direction: str = "top_to_bottom"
    lookup: bool = True


_TYPES = (
    _Type("flowchart", flowchart.HEADER, flowchart.read),
    _Type("class", classes.HEADER, classes.read),
    _Type("state", states.HEADER, states.read, lookup=False),
    _Type("er", entities.HEADER, entities.read, lookup=False),
    _Type("requirement", requirements.HEADER, requirements.read, lookup=False),
    _Type("c4", c4.HEADER, c4.read, lookup=False),
    _Type(c4.DYNAMIC_KIND, c4.DYNAMIC, c4.read, lookup=False),
)
_BY_LINES = (("mindmap", mindmap), ("sequence", sequence))  # those that read all their lines themselves
_BY_HEADER = (  # and those whose header says more
    ("pie", charts.PIE, charts.read_pie),
    ("xychart", charts.XY, charts.read_xy),
    ("timeline", timeline.HEADER, timeline.read),
    ("gantt", gantt.HEADER, gantt.read),
    ("journey", journey.HEADER, journey.read),
    ("quadrantChart", quadrants.HEADER, quadrants.read),
    ("gitGraph", git_graph.HEADER, git_graph.read),
    ("kanban", kanban.HEADER, kanban.read),
    ("packet", packet.HEADER, packet.read),
    ("sankey", sankey.HEADER, sankey.read),
    ("block", blocks.HEADER, blocks.read),
    ("architecture", architecture.HEADER, architecture.read),
    ("radar", radar.HEADER, radar.read),
    ("treemap", treemap.HEADER, treemap.read),
)
_ACCEPTED = (
    "flowchart, graph, classDiagram, sequenceDiagram, stateDiagram-v2, erDiagram, mindmap, timeline, pie, xychart, gantt, journey, "
    "quadrantChart, gitGraph, kanban, packet, sankey, block, requirementDiagram, "
    "architecture-beta, C4Context, C4Container, C4Component, C4Dynamic, C4Deployment, radar-beta, treemap-beta"
)
_NOT_READ = re.compile(  # Mermaid's others
    r"^(?:zenuml|venn|ishikawa|treeView|eventmodeling|wardley|cynefin|railroad|swimlane|usecase)\w*", re.IGNORECASE
)
_FRONT_MATTER = "---"
_MOST_SETTINGS = 20_000  # characters: what is above a header is searched as a whole
_LONGEST_LABEL = 12  # lines a quoted label may run over


def parse(text: str, first_line: int = 1) -> Parsed:
    lines = [(n, raw) for n, raw in _body(list(enumerate(text.splitlines(), first_line)))]
    if not lines:
        b = Builder()
        b.error(first_line, f"no diagram header; accepted: {_ACCEPTED}")
        return b.result()
    (line, raw), rest = lines[0], lines[1:]
    header, _, more = (part.strip() for part in raw.partition(";"))
    rest = [(line, more), *rest] if more else rest
    for kind, module in _BY_LINES:
        if module.HEADER.match(header):
            b = Builder(kind=kind, direction="left_to_right", lookup=False)
            module.read(b, rest)
            return b.result()
    for kind, form, read in _BY_HEADER:
        if form.match(header):
            b = Builder(kind=kind, direction="left_to_right", lookup=False, settings=_above(text, line - first_line))
            read(b, [(line, header), *rest])
            return b.result()
    for type in _TYPES:
        if m := type.header.match(header):
            b = Builder(kind=type.kind, direction=type.direction, lookup=type.lookup)
            b.direction = DIRECTIONS.get(m.groupdict().get("dir"), b.direction)
            return _read(b, type, rest)
    b = Builder()
    if known := _NOT_READ.match(header):
        b.error(line, f"Candide does not read Mermaid's {known[0]}; it reads: {_ACCEPTED}")
    else:
        b.error(line, f"unknown diagram type {header!r}; accepted: {_ACCEPTED}")
    return b.result()


def _above(text: str, lines: int) -> str:
    return "\n".join(text.splitlines()[:lines])[:_MOST_SETTINGS]


def _body(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """From the header on: past blank lines, comments and a front matter (`---` ... `---`)."""
    at = 0
    while at < len(lines):
        stmt = lines[at][1].strip()
        if stmt == _FRONT_MATTER:
            ends = [i for i in range(at + 1, len(lines)) if lines[i][1].strip() == _FRONT_MATTER]
            at = ends[0] + 1 if ends else len(lines)
        elif not stmt or stmt.startswith("%%"):
            at += 1
        else:
            break
    return lines[at:]


def _read(b: Builder, type: _Type, lines: list[tuple[int, str]]) -> Parsed:
    for line, stmt in _statements(lines):
        if not type.read(b, stmt, line):
            parts = statements(stmt)
            for part in parts:
                if len(parts) == 1 or not type.read(b, part, line):
                    b.error(line, f"cannot read this line: {part!r}")
    for g in b.open_groups:
        closing = "end" if b.kind == "flowchart" else "}"
        b.error(g.line, f'"{g.id}" is never closed with "{closing}"')
    if b.open_block:
        b.error(b.open_block[1], f'"{b.open_block[0]}" is never closed with "{"end note" if b.kind == "state" else "}"}"')
    return b.result()


def _statements(lines: list[tuple[int, str]]) -> Iterator[tuple[int, str]]:
    """Each line stripped, with the next ones when a quoted label runs over them."""
    at = 0
    while at < len(lines):
        line, stmt = lines[at][0], lines[at][1].strip()
        at += 1
        if stmt.count('"') % 2 and not stmt.startswith("%%"):
            longer = stmt
            for more in range(at, min(at + _LONGEST_LABEL, len(lines))):
                longer += "\n" + lines[more][1].strip()
                if longer.count('"') % 2 == 0:
                    stmt, at = longer, more + 1
                    break
        stmt = without_end(stmt)
        if stmt:
            yield line, stmt


_FENCE = re.compile(r"^\s*```+\s*(?P<lang>\w*)\s*$")


def mermaid_blocks(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        fence = _FENCE.match(lines[i])
        if fence is None:
            i += 1
            continue
        end = next((j for j in range(i + 1, len(lines)) if _FENCE.match(lines[j])), len(lines))
        if fence.group("lang") == "mermaid":
            body = lines[i + 1 : end]
            blocks.append(Block(i + 2, "".join(f"{ln}\n" for ln in body)))
        i = end + 1
    return blocks


def block_index_at(markdown: str, line: int) -> int | None:
    """The index of the mermaid block whose lines, fences included, hold `line` (1-based), else None."""
    return next(
        (
            index
            for index, block in enumerate(mermaid_blocks(markdown))
            if block.first_line - 1 <= line <= block.first_line + block.text.count("\n")
        ),
        None,
    )
