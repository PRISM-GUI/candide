"""The pictures of a page that nobody has as a file: its formulas and its Mermaid diagrams, drawn from what their address holds."""

from __future__ import annotations

import functools
import pathlib
from collections.abc import Callable

from candide.core import page_pictures
from candide.core.chart_pictures import ChartPicture
from candide.core.diagram_check import Resolution
from candide.core.formula_pictures import FORMULA, draw_formula
from candide.core.mermaid import parse
from candide.core.page_drawings import DIAGRAM, diagram_at
from candide.core.page_pictures import PageImage
from candide.core.svg_draw import draw_svg
from candide.plugins.diagrams import Shown
from candide.ui.diagram_export import svg_of
from candide.ui.diagram_tab import diagram_plan, paint

_PROSE = Resolution("unanchored")  # a page's boxes are not looked for in the code; its tab does that


def is_drawn(address: str) -> bool:
    return address.startswith((FORMULA, DIAGRAM))


def draw(address: str, light: bool) -> PageImage:
    """ValueError for one that cannot be drawn."""
    return PageImage(*(_draw_diagram if address.startswith(DIAGRAM) else draw_formula)(address, light))


def load(address: str, page: pathlib.Path, root: pathlib.Path, allowed: Callable[[str], bool] = lambda _: True, light: bool = False) -> PageImage:
    """Any picture of the file `page` of the project `root`, as page_pictures.load does."""
    return draw(address, light) if is_drawn(address) else page_pictures.load(address, page, root, allowed)


@functools.lru_cache(maxsize=50)
def _draw_diagram(address: str, light: bool) -> tuple[bytes, float]:
    text = diagram_at(address)
    parsed = parse(text)
    if parsed.errors:
        raise ValueError(parsed.errors[0].message)
    if parsed.chart is not None:
        return draw_svg(ChartPicture(parsed.chart).svg(light=light).encode())
    import prism

    diagram = prism.Diagram()
    shown = Shown(parsed, text, None, 0, 1, 0)
    paint(diagram, diagram_plan(shown, {box.id: _PROSE for box in parsed.boxes}, {}))
    diagram.png(max_side=16)  # it lays the cards out, which an SVG does not
    return draw_svg(svg_of(diagram, light=light))
