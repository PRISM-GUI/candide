"""A chart in a diagram's tab: its picture, dark or light as the window is, and its numbers under it, to read and copy."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable

import prism

from candide.core.chart_pictures import ChartPicture, summary_of, table_of
from candide.core.mermaid import AnyChart, Chart
from candide.core.mermaid.model import Radar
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

    def show(self, chart: AnyChart | None) -> None:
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


def chart_summary(chart: AnyChart) -> str:
    return summary_of(chart)


def page_text(chart: AnyChart) -> str:
    """Markdown: the picture, then its table."""
    picture = f"![{_plain(getattr(chart, 'title', '') or 'Chart')}]({_ADDRESS})"
    columns, *rows = [list(map(_plain, row)) for row in table_of(chart)]
    more = [f"\n{len(rows) - _MOST_ROWS} more rows are not shown."] if len(rows) > _MOST_ROWS else []
    lines = [_row(columns), _row(["---", *[_side(chart)] * (len(columns) - 1)]), *map(_row, rows[:_MOST_ROWS]), *more]
    return "\n".join([picture, "", *lines]) + "\n"


def _side(chart: AnyChart) -> str:
    """Numbers stand on the right of their column, words on the left."""
    return "--:" if isinstance(chart, Chart | Radar) else "---"


def _row(cells: list[str]) -> str:
    return f"| {' | '.join(cells)} |"


def _plain(text: str) -> str:
    """Of a file or an agent: none of it is Markdown."""
    return _PUNCTUATION.sub(r"\\\1", text)
