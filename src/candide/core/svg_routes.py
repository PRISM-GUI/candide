"""Arrows of a drawing along rows and columns, round the boxes between their ends, and where their words go."""

from __future__ import annotations

import heapq
import itertools
import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field

Point = tuple[float, float]
Area = tuple[float, float, float, float]  # left, top, right, bottom

SIDES = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
_OUT = (13.0, 21.0)  # from a box to the two tracks beside it
_CLEAR = 4.0  # no arrow comes nearer to a box it does not reach
_BEND, _CROSSING, _SAME_WAY = 24.0, 10.0, 90.0  # what each costs, in units of length
_OFF_CENTRE, _FAR_OFF_CENTRE = 1.2, 40.0  # for each unit from the middle of a side, and at most
# simplify: past these many steps the arrows left are straight lines; a search that keeps what it knows of the page would go further.
_MOST_STEPS, _MOST_STEPS_OF_ONE = 400_000, 60_000


@dataclass(frozen=True)
class End:
    """Where an arrow leaves, or enters."""

    area: Area
    sides: tuple[str, ...] = tuple(SIDES)
    near: Point | None = None  # the part of a side it should be at; None: its middle
    holds_other: bool = False  # the other end is inside this area
    like: str = ""  # arrows alike may go along one another, to or from the end they share
    corner: float = 5.0  # no arrow is nearer to one, unless in the middle of the side

    @property
    def middle(self) -> Point:
        return self.near or middle_of(self.area)


def middle_of(area: Area) -> Point:
    return (area[0] + area[2]) / 2, (area[1] + area[3]) / 2


def touch(a: Area, b: Area) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def routes(links: list[tuple[End, End]], boxes: list[Area]) -> list[list[Point]]:
    """The corners of each arrow, its ends included."""
    page = _Page.of(links, boxes)
    return [_straightened(page.route(*link) or _straight(*link)) for link in links]


def _straight(source: End, target: End) -> list[Point]:
    return [_way_out(source.area, middle_of(target.area)), _way_out(target.area, middle_of(source.area))]


def _way_out(area: Area, towards: Point) -> Point:
    """Where a line from its middle leaves it."""
    (x, y), across, down = middle_of(area), towards[0] - middle_of(area)[0], towards[1] - middle_of(area)[1]
    out = max(abs(across) / max((area[2] - area[0]) / 2, 1), abs(down) / max((area[3] - area[1]) / 2, 1))
    return (x + across / out, y + down / out) if out > 1 else (x, y)


def _straightened(points: list[Point]) -> list[Point]:
    """Without those in the middle of a line, or said twice."""
    kept: list[Point] = []
    for point in points:
        if kept and _near(kept[-1], point):
            continue
        if len(kept) > 1 and (_level(kept[-2], kept[-1], point, 0) or _level(kept[-2], kept[-1], point, 1)):
            kept.pop()
        kept.append(point)
    return kept if len(kept) > 1 else [*kept, *points[-1:]]


def _near(a: Point, b: Point) -> bool:
    return abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) < 0.01


def _level(a: Point, b: Point, c: Point, axis: int) -> bool:
    return abs(a[axis] - b[axis]) < 0.01 and abs(b[axis] - c[axis]) < 0.01


_Shared = tuple[str, Area, str]  # an end: which one, where, and what it is like
Place = tuple[int, int]  # in the columns and the rows of the page
Step = tuple[Place, int]  # and the axis along which it was reached: 0 across, 1 down
Gates = dict[Step, tuple[float, Point]]  # places beside a box, each with its cost and the point of the box it leads to


@dataclass(frozen=True)
class _Trip:
    """One arrow to find a way for."""

    starts: Gates
    goals: Gates
    around: Area  # the goals
    ends: frozenset[_Shared]
    closed: set[Place]  # to this arrow only


@dataclass
class _Page:
    xs: list[float]
    ys: list[float]
    closed: set[Place]  # in a box, or too near
    taken: dict[Step, set[_Shared]] = field(default_factory=dict)  # which ends the arrows there have
    steps: int = 0

    @staticmethod
    def of(links: list[tuple[End, End]], boxes: list[Area]) -> _Page:
        ends = [end for link in links for end in link]
        areas = {*boxes, *(end.area for end in ends)}
        inner = {end.area for end in ends if end.holds_other}
        xs, ys = (_tracks(areas, inner, {end.middle[axis] for end in ends}, axis) for axis in (0, 1))
        page = _Page(xs, ys, set())
        for box in boxes:
            page.closed |= page._inside(box, _CLEAR)
        return page

    def _inside(self, area: Area, more: float) -> set[Place]:
        columns, rows = (
            range(bisect_right(lines, area[axis] - more), bisect_left(lines, area[axis + 2] + more)) for axis, lines in enumerate((self.xs, self.ys))
        )
        return set(itertools.product(columns, rows))

    def route(self, source: End, target: End) -> list[Point] | None:
        """The cheapest way; the next arrows pay to go along it, unless they share one of its ends."""
        closed = set().union(*(self._inside(end.area, 0) for end in (source, target) if not end.holds_other))
        ends = frozenset({("from", source.area, source.like), ("to", target.area, target.like)})
        starts, goals = self._gates(source, closed, ends), self._gates(target, closed, ends)
        if not starts or not goals:
            return None
        found = self._search(_Trip(starts, goals, self._around(goals), ends, closed))
        if found is None:
            return None
        steps, gate = found
        for step in steps:
            self.taken.setdefault(step, set()).update(ends)
        return [starts[steps[0]][1], *map(self._point, steps), goals[gate][1]]

    def _point(self, step: Step) -> Point:
        (column, row), _axis = step
        return self.xs[column], self.ys[row]

    def _gates(self, end: End, closed: set[Place], ends: frozenset[_Shared]) -> Gates:
        gates: Gates = {}
        for side in end.sides:
            axis = 0 if SIDES[side][0] else 1
            out = SIDES[side][axis]
            edge = end.area[axis + 2] if out > 0 else end.area[axis]
            beside = _place_of((self.xs, self.ys)[axis], edge + out * _OUT[0] * (-1 if end.holds_other else 1))
            along = (self.ys, self.xs)[axis]
            low, high = end.area[1 - axis], end.area[3 - axis]
            corner = min(end.corner, (high - low) / 2 - 0.5)
            for at in range(bisect_left(along, low + corner), bisect_right(along, high - corner)):
                place = (beside, at) if axis == 0 else (at, beside)
                if place not in self.closed and place not in closed:
                    point = (edge, along[at]) if axis == 0 else (along[at], edge)
                    aside = min(_OFF_CENTRE * abs(along[at] - end.middle[1 - axis]), _FAR_OFF_CENTRE)
                    gates[place, axis] = aside + self._crowd(place, axis, ends), point
        return gates

    def _around(self, gates: Gates) -> Area:
        xs, ys = zip(*map(self._point, gates))
        return min(xs), min(ys), max(xs), max(ys)

    def _search(self, trip: _Trip) -> tuple[list[Step], Step] | None:
        """A*: the steps, and the goal the last one is beside."""
        costs = {step: cost for step, (cost, _point) in trip.starts.items()}
        before: dict[Step, Step] = {}
        heap = [(cost + self._left(step, trip), cost, step, ()) for step, cost in costs.items()]
        heapq.heapify(heap)
        for _ in range(_MOST_STEPS_OF_ONE):
            if not heap or self.steps >= _MOST_STEPS:
                return None
            self.steps += 1
            _whole, cost, step, goal = heapq.heappop(heap)
            if goal:
                return _walked(step, before), goal
            if cost > costs[step]:
                continue
            for way in (0, 1):
                if gate := trip.goals.get((step[0], way)):
                    whole = cost + gate[0] + _BEND * (way != step[1])
                    heapq.heappush(heap, (whole, whole, step, (step[0], way)))
            for after, more in self._onwards(step, trip):
                if cost + more < costs.get(after, math.inf):
                    costs[after], before[after] = cost + more, step
                    heapq.heappush(heap, (cost + more + self._left(after, trip), cost + more, after, ()))
        return None

    def _onwards(self, step: Step, trip: _Trip) -> Iterator[tuple[Step, float]]:
        (column, row), axis = step
        for way, aside in ((0, 1), (0, -1), (1, 1), (1, -1)):
            place = (column + aside, row) if way == 0 else (column, row + aside)
            if not (0 <= place[0] < len(self.xs) and 0 <= place[1] < len(self.ys)) or place in self.closed or place in trip.closed:
                continue
            length = abs(self.xs[place[0]] - self.xs[column]) + abs(self.ys[place[1]] - self.ys[row])
            yield (place, way), length + _BEND * (way != axis) + self._crowd(place, way, trip.ends)

    def _crowd(self, place: Place, axis: int, ends: frozenset) -> float:
        along, across = self.taken.get((place, axis)), self.taken.get((place, 1 - axis))
        shares_one = along and len(along & ends) == 1
        return (_SAME_WAY if along and not shares_one else 0) + (_CROSSING if across and not across & ends else 0)

    def _left(self, step: Step, trip: _Trip) -> float:
        """No goal is nearer than this."""
        (x, y), (left, top, right, bottom) = self._point(step), trip.around
        return max(left - x, 0, x - right) + max(top - y, 0, y - bottom)


def _tracks(areas: set[Area], inner: set[Area], middles: set[float], axis: int) -> list[float]:
    """Where an arrow may go along: beside each box, and through its middle and its quarters."""
    tracks = set(middles)
    for area in areas:
        low, high = area[axis], area[axis + 2]
        tracks |= {low - out for out in _OUT} | {high + out for out in _OUT} | {low + (high - low) * part for part in (0.25, 0.5, 0.75)}
        if area in inner:
            tracks |= {low + _OUT[0], high - _OUT[0]}
    return sorted({round(track, 1) for track in tracks})


def _place_of(lines: list[float], value: float) -> int:
    return min(bisect_left(lines, value - 0.06), len(lines) - 1)


def _walked(step: Step, before: dict[Step, Step]) -> list[Step]:
    steps = [step]
    while steps[-1] in before:
        steps.append(before[steps[-1]])
    return steps[::-1]


def places_for_words(found: list[list[Point]], widths: list[float], height: float, boxes: list[Area]) -> list[Area]:
    """Of the words of each arrow, of these widths; 0: it has none."""
    lines, taken, areas = [area for route in found for area in _line_areas(route)], list(boxes), []
    for route, width in zip(found, widths):
        areas.append(_place_for_words(route, width, height, taken, lines) if width else (0.0, 0.0, 0.0, 0.0))
        taken += areas[-1:] if width else []
    return areas


def _place_for_words(route: list[Point], width: float, height: float, boxes: list[Area], lines: list[Area]) -> Area:
    """Beside a part of the arrow, one that goes along them first, where no box and no other words are, nor a line when it can be."""
    parts = sorted(zip(route, route[1:]), key=lambda part: (abs(part[1][0] - part[0][0]) < width, -math.dist(*part)))
    areas = [area for part in parts for area in _beside(part, width, height)]
    return min(areas, key=lambda area: 10 * sum(touch(area, box) for box in boxes) + sum(touch(area, line) for line in lines))


def _beside(part: tuple[Point, Point], width: float, height: float) -> list[Area]:
    (x1, y1), (x2, y2) = part
    middles = [(x1 + (x2 - x1) * at, y1 + (y2 - y1) * at) for at in (0.5, 0.3, 0.7)]
    if abs(x2 - x1) >= abs(y2 - y1):
        corners = [(x - width / 2, y + away) for x, y in middles for away in (-height - 2, 2)]
    else:
        corners = [(x + away, y - height / 2) for x, y in middles for away in (4, -width - 4)]
    return [(x, y, x + width, y + height) for x, y in corners]


def _line_areas(route: list[Point]) -> list[Area]:
    return [(min(a[0], b[0]) - 1, min(a[1], b[1]) - 1, max(a[0], b[0]) + 1, max(a[1], b[1]) + 1) for a, b in zip(route, route[1:])]
