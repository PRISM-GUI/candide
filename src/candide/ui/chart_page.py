"""A chart in a diagram's tab: its picture, dark or light as the window is, and its numbers under it, to read and copy."""

from __future__ import annotations

import itertools
import logging
import re
import threading
from collections.abc import Callable

import prism

from candide.core.chart_svg import ChartPicture, names_of, number, series_names, shares
from candide.core.mermaid import Chart
from candide.core.svg_draw import draw_svg
from candide.ui.diagram_export import svg_of

_LOGGER = logging.getLogger(__name__)
_ADDRESS = "chart.svg"  # of the picture, in the page
_MOST_ROWS = 200
_PUNCTUATION = re.compile(r"([!-/:-@\[-`{-~])")


class ChartPage(prism.Model):
    """UI thread only. `document` shows the chart last given to `show`; `shown` and `hidden` say whether there is one."""

    shown = prism.field(False)
    hidden = prism.field(True)

    def __init__(self, document, post: Callable[[Callable[[], None]], object], light: bool = False):
        super().__init__()
        self.document, self._post, self._light = document, post, light
        self.picture: ChartPicture | None = None

    def show(self, chart: Chart | None) -> None:
        if chart == (self.picture.chart if self.picture else None):
            return
        self.picture = ChartPicture(chart) if chart else None
        self.shown.value, self.hidden.value = chart is not None, chart is None
        if self.picture:
            self.document.set_text(page_text(chart), markdown=True)
            self._start_drawing()

    def set_light(self, light: bool) -> None:
        if light != self._light:
            self._light = light
            if self.picture:
                self._start_drawing()

    def _start_drawing(self) -> None:
        threading.Thread(target=self._draw, args=(self.picture, self._light), name="candide-chart", daemon=True).start()

    def _draw(self, picture: ChartPicture, light: bool) -> None:
        try:
            drawn = draw_svg(svg_of(picture, light=light))
        except ValueError as error:  # its title shows, and its numbers
            _LOGGER.warning("cannot draw a chart: %s", error)
            drawn = None, 1.0
        self._post(lambda: self._give(picture, light, *drawn))

    def _give(self, picture: ChartPicture, light: bool, png: bytes | None, scale: float) -> None:
        if picture is self.picture and light == self._light:  # nothing newer was asked for meanwhile
            self.document.set_image(_ADDRESS, png, scale)


def chart_summary(chart: Chart) -> str:
    if chart.kind == "pie":
        return "Pie chart, drawn as bars, the largest first"
    return f"Chart of {sum(len(each.values) for each in chart.series)} values"


def page_text(chart: Chart) -> str:
    """Markdown: the picture, then a table with a row for each place along the x-axis."""
    picture = f"![{_plain(chart.title or 'Chart')}]({_ADDRESS})"
    rows = _rows(chart)
    more = [f"\n{len(rows) - _MOST_ROWS} more rows are not shown."] if len(rows) > _MOST_ROWS else []
    lines = [_row(["", *_columns(chart)]), _row(["---", *["--:"] * len(_columns(chart))]), *map(_row, rows[:_MOST_ROWS]), *more]
    return "\n".join([picture, "", *lines]) + "\n"


def _columns(chart: Chart) -> list[str]:
    return ["Value", "Share"] if chart.kind == "pie" else list(map(_plain, series_names(chart)))


def _rows(chart: Chart) -> list[list[str]]:
    names = map(_plain, names_of(chart))
    if chart.kind == "pie":
        values = map(number, chart.series[0].values)
        return list(map(list, zip(names, values, shares(chart))))
    columns = itertools.zip_longest(*(map(number, each.values) for each in chart.series), fillvalue="")
    return [[name, *cells] for name, cells in zip(names, columns)]


def _row(cells: list[str]) -> str:
    return f"| {' | '.join(cells)} |"


def _plain(text: str) -> str:
    """Of a file or an agent: none of it is Markdown."""
    return _PUNCTUATION.sub(r"\\\1", text)
