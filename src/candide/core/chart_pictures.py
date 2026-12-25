"""The picture, the numbers and one line on each kind of Mermaid chart: what its tab, its exports and the agents are given."""

from __future__ import annotations

from dataclasses import dataclass
from types import ModuleType

from candide.core import (
    architecture_svg, blocks_svg, chart_svg, gantt_svg, git_graph_svg, journey_svg, kanban_svg, packet_svg, quadrants_svg, radar_svg, sankey_svg, treemap_svg,
)
from candide.core.mermaid import AnyChart, Chart
from candide.core.mermaid.model import Architecture, Blocks, Gantt, GitGraph, Journey, Kanban, Packet, Quadrants, Radar, Sankey, Treemap
from candide.core.svg_marks import DARK, LIGHT

_KINDS: dict[type, ModuleType] = {  # each has `drawn(chart, look)`, `table`, `summary` and `count`
    Architecture: architecture_svg,
    Blocks: blocks_svg,
    Chart: chart_svg,
    Gantt: gantt_svg,
    GitGraph: git_graph_svg,
    Journey: journey_svg,
    Kanban: kanban_svg,
    Packet: packet_svg,
    Quadrants: quadrants_svg,
    Radar: radar_svg,
    Sankey: sankey_svg,
    Treemap: treemap_svg,
}


@dataclass(frozen=True)
class ChartPicture:
    """What the menu that saves a diagram asks of one."""

    chart: AnyChart

    def cards(self) -> tuple[AnyChart, ...]:
        return (self.chart,)

    def svg(self, *, light: bool = False) -> str:
        return _KINDS[type(self.chart)].drawn(self.chart, LIGHT if light else DARK)


def table_of(chart: AnyChart) -> list[list[str]]:
    """The names of the columns, then a row for each thing the chart shows."""
    return _KINDS[type(chart)].table(chart)


def summary_of(chart: AnyChart) -> str:
    return _KINDS[type(chart)].summary(chart)


def count_of(chart: AnyChart) -> int:
    return _KINDS[type(chart)].count(chart)
