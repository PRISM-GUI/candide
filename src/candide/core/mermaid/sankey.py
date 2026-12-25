"""sankey: how much flows from one name to another, a line of comma-separated values each."""

import csv
import math
import re
from graphlib import CycleError, TopologicalSorter

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Flow, Sankey
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^sankey(?:-beta)?$")
MOST = 200
_LARGEST = 1e15


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    flows: list[Flow] = []
    for line, stmt in bare_lines(lines[1:]):
        if is_aside(stmt):
            continue
        if len(flows) == MOST:
            b.error(line, f"a sankey has at most {MOST} flows")
            break
        try:
            flows.append(_flow(stmt))
        except ValueError as error:
            b.error(line, str(error))
    if not b.errors:
        _check(b, flows, lines[0][0])
    b.chart = Sankey(tuple(flows))


def _flow(stmt: str) -> Flow:
    try:
        source, target, said = (cell.strip() for cell in next(csv.reader([stmt], skipinitialspace=True, strict=True)))
        value = float(said)
    except (csv.Error, ValueError):
        raise ValueError(f"cannot read this line: {short_label(stmt)!r}; a flow goes as in Coal,Heat,12.5") from None
    if not source or not target:
        raise ValueError("a flow goes from a name to another one")
    if not 0 <= value <= _LARGEST:
        raise ValueError(f"a flow is a number from 0 to {_LARGEST:g}")
    return Flow(short_label(source), short_label(target), value)


def _check(b: Builder, flows: list[Flow], header: int) -> None:
    if not math.fsum(flow.value for flow in flows):
        b.error(header, "nothing to draw: a sankey needs flows such as Coal,Heat,12.5")
        return
    before = {name: {flow.source for flow in flows if flow.target == name} for name in {flow.target for flow in flows}}
    try:
        TopologicalSorter(before).prepare()
    except CycleError as error:
        b.error(header, f"a sankey does not flow in a circle: {' to '.join(reversed(error.args[1]))}")
