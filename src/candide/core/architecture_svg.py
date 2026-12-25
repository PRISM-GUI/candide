"""A Mermaid architecture drawn as an SVG: each service on the side its wires say, in the frame of its group."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace

from candide.core.mermaid.model import Architecture, Group, Service, Wire
from candide.core.service_icons import ICON, draw_icon
from candide.core.svg_marks import (
    LINE, MARGIN, TEXT, WIDTH, Look, draw_box, draw_dot, draw_head, draw_line, draw_text, draw_title, shortened, svg_page, widest, wrapped,
)
from candide.core.svg_routes import SIDES, Area, End, Point, middle_of, places_for_words, routes
from candide.core.svg_text import text_width

_LEAST, _MOST, _LINES = 92.0, 140.0, 3  # how wide a service is; the lines of its name
_PADDING, _FRAME = 9.0, 24.0  # around a service's words; around what a group holds
_JUNCTION = 10.0
_ACROSS, _DOWN = 58.0, 50.0  # between two services
_LONGEST_WORDS = 150.0  # beside a wire
_TALLEST = 4000.0  # all of it
_MOST_COLUMNS = 6  # of services no wire joins, before a new row

Cells = dict[str, tuple[int, int]]  # each child of a group: its column and its row


@dataclass(frozen=True)
class _Size:
    width: float
    height: float
    port: Point  # from its corner: what is level with the ports of its neighbours
    held: tuple[tuple[str, float, float], ...] = ()  # in a group: its children, each with where its corner is


def summary(chart: Architecture) -> str:
    return f"Architecture of {count(chart)} services"


def count(chart: Architecture) -> int:
    return sum(not service.is_junction for service in chart.services)


def table(chart: Architecture) -> list[list[str]]:
    labels = {service.id: service.label or service.id for service in chart.services}
    titles = {group.id: group.title for group in chart.groups}
    rows = [[labels[each.id], titles.get(each.group, ""), ", ".join(_joined(chart, each.id, labels))] for each in chart.services if not each.is_junction]
    return [["", "In", "Joined to"], *rows]


def _joined(chart: Architecture, id: str, labels: dict[str, str]) -> Iterator[str]:
    """What is at the other end of its wires, or past the junctions they lead to."""
    junctions = {service.id for service in chart.services if service.is_junction}
    left, seen = deque([id]), {id}
    while left:
        here = left.popleft()
        for wire in chart.wires:
            other = wire.target if wire.source == here else wire.source if wire.target == here else None
            if other is None or other in seen:
                continue
            seen.add(other)
            if other in junctions:
                left.append(other)
            else:
                yield f"{labels[other]} ({wire.label})" if wire.label else labels[other]


def drawn(chart: Architecture, look: Look) -> str:
    chart = replace(chart, services=tuple(_with_short_label(service) for service in chart.services))
    size, places = _laid_out(chart)
    top, title = draw_title(chart.title, look)
    scale = min(1.0, (WIDTH - 2 * MARGIN) / size.width, _TALLEST / size.height)
    left = (WIDTH / scale - size.width) / 2  # in the units of the drawing, smaller than those of the page when it is wide
    areas = {id: (x + left, y, x + left + own.width, y + own.height) for id, (x, y, own) in places.items()}
    parts = [*_frames(chart, areas, look), *_wires(chart, areas, look), *(_service(each, areas[each.id], look) for each in chart.services)]
    return svg_page(top + size.height * scale + MARGIN, [title, _scaled(parts, top, scale)], look)


def _scaled(parts: list[str], top: float, scale: float) -> str:
    return f'<g transform="translate(0 {top:.1f}) scale({scale:.4f})">' + "\n".join(parts) + "</g>"


def _with_short_label(service: Service) -> Service:
    return replace(service, label=shortened(service.label, _MOST * _LINES))


def _laid_out(chart: Architecture) -> tuple[_Size, dict[str, tuple[float, float, _Size]]]:
    """How large all of it is, and each service's and group's corner and size: a group before what it holds."""
    gaps = _gaps(chart)
    sizes = {service.id: _service_size(service) for service in chart.services}
    for group in [*reversed(chart.groups), None]:
        id = group.id if group else None
        sizes[id] = _group_size(_cells(chart, id), sizes, gaps, _ways_out(chart, id), framed=group is not None)
    places: dict[str, tuple[float, float, _Size]] = {}
    _place(None, 0.0, 0.0, sizes, places)
    return sizes[None], places


def _gaps(chart: Architecture) -> tuple[float, float]:
    """Wider when wires have words."""
    words = widest((wire.label for wire in chart.wires), _LONGEST_WORDS)
    return max(_ACROSS, words + 20), _DOWN + (LINE if words else 0)


def _service_size(service: Service) -> _Size:
    if service.is_junction:
        return _of_middle(_JUNCTION, _JUNCTION)
    lines = _label_lines(service)
    width = min(max(_LEAST, widest(lines, _MOST) + 2 * _PADDING), _MOST + 2 * _PADDING)
    return _of_middle(width, 2 * _PADDING + ICON + 4 + LINE * len(lines))


def _of_middle(width: float, height: float) -> _Size:
    return _Size(width, height, (width / 2, height / 2))


def _label_lines(service: Service) -> list[str]:
    return wrapped(service.label, _MOST, _LINES)


def _place(id: str | None, x: float, y: float, sizes: dict[str | None, _Size], places: dict) -> None:
    if id is not None:
        places[id] = x, y, sizes[id]
    for child, across, down in sizes[id].held:
        _place(child, x + across, y + down, sizes, places)


def _group_size(cells: Cells, sizes: dict[str | None, _Size], gaps: tuple[float, float], ways_out: list[str | None], framed: bool) -> _Size:
    """Its children, those of a column with their ports in one line, and those of a row. `ways_out`: the children whose
    ports are the group's, for the columns and for the rows."""
    if not cells:
        return _of_middle(_LEAST, _LEAST / 2)
    starts = (_FRAME, _FRAME + LINE) if framed else (0.0, 0.0)
    (across, width), (down, height) = (_in_line(cells, sizes, axis, starts[axis], gaps[axis]) for axis in (0, 1))
    whole = width + starts[0], height + starts[0]
    ports = (whole[axis] / 2 if id is None else places[id] + sizes[id].port[axis] for axis, (id, places) in enumerate(zip(ways_out, (across, down))))
    return _Size(*whole, tuple(ports), tuple((id, across[id], down[id]) for id in cells))


def _in_line(cells: Cells, sizes: dict[str | None, _Size], axis: int, start: float, gap: float) -> tuple[dict[str, float], float]:
    """Along one axis: where each child is, its port level with the others' of its track, and where the last track ends."""
    places, end = {}, start
    for track in sorted({cell[axis] for cell in cells.values()}):
        held = {id: sizes[id] for id, cell in cells.items() if cell[axis] == track}
        level = start + max(size.port[axis] for size in held.values())
        places |= {id: level - size.port[axis] for id, size in held.items()}
        end = max(places[id] + (size.width, size.height)[axis] for id, size in held.items())
        start = end + gap
    return places, end


def _ways_out(chart: Architecture, group: str | None) -> list[str | None]:
    """The child a wire from above or below leads into, and the one a wire from beside does; None without one."""
    child_around = _child_around(chart, _children(chart, group))
    ways: list[str | None] = [None, None]
    for wire in chart.wires:
        a, b = child_around(wire.source), child_around(wire.target)
        for child, side in ((a, wire.source_side), (b, wire.target_side)):
            axis = 0 if SIDES[side][1] else 1
            if child is not None and None in (a, b) and ways[axis] is None:
                ways[axis] = child
    return ways


Steps = dict[str, list[tuple[str, int, int]]]  # from each child to others: how many columns and rows further


def _cells(chart: Architecture, group: str | None) -> Cells:
    """Each child of `group` on the side of its neighbours the wires say, those no wire joins one after the other."""
    children = _children(chart, group)
    steps = _steps(chart, children)
    cells: Cells = {}
    row, column = 0, 0
    for child in children:
        if child in cells:
            continue
        joined = _walk(child, steps)
        if column and column + _wide(joined) > _MOST_COLUMNS:
            row, column = max(y for _x, y in cells.values()) + 1, 0
        left, top = min(x for x, _y in joined.values()), min(y for _x, y in joined.values())
        cells |= {id: (x - left + column, y - top + row) for id, (x, y) in joined.items()}
        column += _wide(joined)
    return cells


def _children(chart: Architecture, group: str | None) -> list[str]:
    return [*(each.id for each in chart.services if each.group == group), *(each.id for each in chart.groups if each.parent == group)]


def _wide(cells: Cells) -> int:
    columns = [x for x, _y in cells.values()]
    return max(columns) - min(columns) + 1


def _child_around(chart: Architecture, children: list[str]) -> Callable[[str], str | None]:
    """Of any service: the one of `children` it is, or is in."""
    above, among = {**{each.id: each.group for each in chart.services}, **{each.id: each.parent for each in chart.groups}}, set(children)

    def found(id: str | None) -> str | None:
        while id is not None and id not in among:
            id = above[id]
        return id

    return found


def _steps(chart: Architecture, children: list[str]) -> Steps:
    child_around = _child_around(chart, children)
    steps: Steps = {child: [] for child in children}
    asked = [(a, b, SIDES[way]) for way, ids in chart.aligned for a, b in zip(ids, ids[1:])]
    asked += [(wire.source, wire.target, _step(wire)) for wire in chart.wires]
    for source, target, (across, down) in asked:
        a, b = child_around(source), child_around(target)
        if a is not None and b is not None and a != b:
            steps[a].append((b, across, down))
            steps[b].append((a, -across, -down))
    return steps


def _step(wire: Wire) -> tuple[int, int]:
    """From the right of one to the left of another, a column further; to the top of another, a row further too."""
    leaves, enters = SIDES[wire.source_side], SIDES[wire.target_side]
    if leaves == enters:
        return abs(leaves[1]), abs(leaves[0])
    if leaves[0] == -enters[0] and leaves[1] == -enters[1]:
        return leaves
    return leaves[0] - enters[0], leaves[1] - enters[1]


def _walk(first: str, steps: Steps) -> Cells:
    """All those wires join to `first`, each in a cell of its own."""
    cells, taken, left = {first: (0, 0)}, {(0, 0)}, deque([first])
    while left:
        here = left.popleft()
        for other, across, down in steps[here]:
            if other not in cells:
                cells[other] = _free_cell((cells[here][0] + across, cells[here][1] + down), taken, sideways=bool(across))
                taken.add(cells[other])
                left.append(other)
    return cells


def _free_cell(cell: tuple[int, int], taken: set[tuple[int, int]], sideways: bool) -> tuple[int, int]:
    """That one, or the nearest free one of its column when it was reached sideways, of its row otherwise."""
    (x, y), away = cell, 0
    while True:
        for at in (away, -away):
            other = (x, y + at) if sideways else (x + at, y)
            if other not in taken:
                return other
        away += 1


def _frames(chart: Architecture, areas: dict[str, Area], look: Look) -> Iterator[str]:
    for group in chart.groups:
        left, top, right, bottom = areas[group.id]
        yield draw_box(left, top, right - left, bottom - top, "none", 8, look.soft if group.parent is None else look.grid)
        title = shortened(group.title, right - left - 2 * _PADDING)
        yield draw_text(title, left + _PADDING + 2, top + _PADDING + LINE / 2, look.soft, bold=True)


def _title_area(group: Group, area: Area) -> Area:
    left, top, right, _bottom = area
    return left + _PADDING, top + _PADDING, min(left + _PADDING + text_width(group.title, TEXT, bold=True) + 4, right - _PADDING), top + _PADDING + LINE


def _service(service: Service, area: Area, look: Look) -> str:
    left, top, right, bottom = area
    middle, centre = middle_of(area)
    if service.is_junction:
        return draw_dot(middle, centre, _JUNCTION / 2, look.soft, look.background)
    said = _label_lines(service)
    first = top + _PADDING + ICON + 4 + LINE / 2
    return "".join([
        draw_box(left, top, right - left, bottom - top, look.grid, 6),
        draw_icon(service.icon, (middle, top + _PADDING + ICON / 2), right - left - 2 * _PADDING, look),
        *(draw_text(line, middle, first + LINE * at, look.ink, anchor="middle") for at, line in enumerate(said)),
    ])  # fmt: skip


def _wires(chart: Architecture, areas: dict[str, Area], look: Look) -> list[str]:
    boxes = [areas[service.id] for service in chart.services] + [_title_area(group, areas[group.id]) for group in chart.groups]
    found = routes([_ends(wire, at, areas) for at, wire in enumerate(chart.wires)], boxes)
    said = [shortened(wire.label, _LONGEST_WORDS) for wire in chart.wires]
    areas_of_words = places_for_words(found, [text_width(words, TEXT) for words in said], LINE, boxes)
    words = [draw_text(each, area[0], (area[1] + area[3]) / 2, look.ink) for each, area in zip(said, areas_of_words) if each]
    return [*(_wire(wire, route, look) for wire, route in zip(chart.wires, found)), *words]


def _ends(wire: Wire, at: int, areas: dict[str, Area]) -> tuple[End, End]:
    like = f"wire {at}" if wire.head_at_source or wire.label else f"head {wire.head_at_target}"
    return (
        End(areas[wire.from_group or wire.source], (wire.source_side,), middle_of(areas[wire.source]), like=like),
        End(areas[wire.to_group or wire.target], (wire.target_side,), middle_of(areas[wire.target]), like=like),
    )


def _wire(wire: Wire, route: list[Point], look: Look) -> str:
    heads = [draw_head(route[1], route[0], look.soft)] * wire.head_at_source + [draw_head(route[-2], route[-1], look.soft)] * wire.head_at_target
    return draw_line(route, look.soft, 2) + "".join(heads)
