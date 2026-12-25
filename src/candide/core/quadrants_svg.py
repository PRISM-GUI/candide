"""A Mermaid quadrantChart drawn as an SVG."""

from __future__ import annotations

from candide.core.mermaid.model import Point, Quadrants
from candide.core.svg_marks import LINE, LONGEST_NAME, MARGIN, TEXT, WIDTH, Look, draw_box, draw_dot, draw_text, draw_title, shortened, svg_page
from candide.core.svg_text import text_width

_LEFT, _SIDE, _HEIGHT = MARGIN + 24, WIDTH - 2 * MARGIN - 24, 560.0
_RIGHTS_TOPS = ((True, True), (False, True), (False, False), (True, False))  # of each quarter, as Mermaid numbers them
_DOT = 5.0

Area = tuple[float, float, float, float]  # left, top, right, bottom


def summary(chart: Quadrants) -> str:
    return f"Quadrants with {count(chart)} points"


def count(chart: Quadrants) -> int:
    return len(chart.points)


def table(chart: Quadrants) -> list[list[str]]:
    across, up = (" to ".join(filter(None, ends)) or axis for ends, axis in ((chart.x_ends, "x"), (chart.y_ends, "y")))
    return [["", across, up, "Quadrant"], *([p.name, f"{p.x:g}", f"{p.y:g}", chart.names[_quarter_of(p)]] for p in chart.points)]


def _quarter_of(point: Point) -> int:
    return _RIGHTS_TOPS.index((point.x >= 0.5, point.y >= 0.5))


def drawn(chart: Quadrants, look: Look) -> str:
    top, title = draw_title(chart.title, look)
    parts = [title, *_quarters(chart, top, look), *_ends(chart, top, look), *_points(chart, top, look)]
    return svg_page(top + _HEIGHT + LINE + MARGIN, parts, look)


def _quarters(chart: Quadrants, top: float, look: Look) -> list[str]:
    parts = []
    for right, high in _RIGHTS_TOPS:
        x, y = _LEFT + right * _SIDE / 2, top + (not high) * _HEIGHT / 2
        parts.append(draw_box(x + 1, y + 1, _SIDE / 2 - 2, _HEIGHT / 2 - 2, look.background, 4, edge=look.grid))
    for name, (left, over, right, under) in zip(chart.names, _areas_of_names(chart, top)):
        parts.append(draw_text(shortened(name, _SIDE / 2 - 24), (left + right) / 2, (over + under) / 2, look.soft, anchor="middle", bold=True))
    return parts


def _areas_of_names(chart: Quadrants, top: float) -> list[Area]:
    areas = []
    for name, (right, high) in zip(chart.names, _RIGHTS_TOPS):
        x, y = _LEFT + _SIDE * (0.75 if right else 0.25), top + (not high) * _HEIGHT / 2 + 18
        half = min(text_width(name, TEXT, bold=True), _SIDE / 2 - 24) / 2
        areas.append((x - half, y - LINE / 2, x + half, y + LINE / 2))
    return areas


def _ends(chart: Quadrants, top: float, look: Look) -> list[str]:
    """What the two sides of each axis are called, under and beside them."""
    parts = []
    for at, (across, up) in enumerate(zip(chart.x_ends, chart.y_ends)):
        x, y = _LEFT + _SIDE * (0.25 + 0.5 * at), top + _HEIGHT * (0.75 - 0.5 * at)
        parts.append(draw_text(shortened(across, _SIDE / 2 - 10), x, top + _HEIGHT + 14, look.soft, anchor="middle"))
        parts.append(draw_text(shortened(up, _HEIGHT / 2 - 10), MARGIN + 6, y, look.soft, anchor="middle", turn=-90))
    return parts


def _points(chart: Quadrants, top: float, look: Look) -> list[str]:
    places = [(_LEFT + point.x * _SIDE, top + (1 - point.y) * _HEIGHT) for point in chart.points]
    dots = [draw_dot(x, y, _DOT, look.colours[0], look.background) for x, y in places]
    taken = [*_areas_of_names(chart, top), *((x - _DOT, y - _DOT, x + _DOT, y + _DOT) for x, y in places)]
    names = []
    for point, (x, y) in zip(chart.points, places):
        name = shortened(point.name, LONGEST_NAME)
        area = _free_area(x, y, text_width(name, TEXT), taken, (_LEFT, top, _LEFT + _SIDE, top + _HEIGHT))
        taken.append(area)
        names.append(draw_text(name, area[0], (area[1] + area[3]) / 2, look.ink))
    return [*dots, *names]


def _free_area(x: float, y: float, width: float, taken: list[Area], inside: Area) -> Area:
    """Beside the point, over or under it: the first place no other name nor point has, else beside it."""
    far, half = _DOT + 4, LINE / 2
    corners = [(x + far, y - half), (x - far - width, y - half), (x - width / 2, y - far - LINE), (x - width / 2, y + far)]
    areas = [(left, top, left + width, top + LINE) for left, top in corners]
    within = [a for a in areas if a[0] >= inside[0] and a[1] >= inside[1] and a[2] <= inside[2] and a[3] <= inside[3]]
    return next((area for area in within if not any(_touch(area, other) for other in taken)), (within or areas)[0])


def _touch(a: Area, b: Area) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
