"""A Mermaid gantt drawn as an SVG: a row a task, in the order of the text, over the days."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from candide.core.mermaid.model import Gantt, Task
from candide.core.mermaid.moments import written
from candide.core.svg_marks import LINE, MARGIN, TEXT, WIDTH, Look, draw_box, draw_diamond, draw_legend, draw_line, draw_text, draw_title, svg_page
from candide.core.svg_rows import Rows, draw_names, rows_of
from candide.core.svg_text import text_width

_SECOND, _HOUR, _DAY = 1, 3600, 86400
_STEPS = [  # between two marks of the axis, in seconds
    *(power * times for power in (0.001, 0.01, 0.1) for times in (1, 2, 5)), 1, 2, 5, 10, 15, 30,
    *(60 * times for times in (1, 2, 5, 10, 15, 30)), *(_HOUR * times for times in (1, 2, 3, 6, 12)), *(_DAY * times for times in (1, 2, 7, 14)),
]
_MONTHS = [1, 3, 6, *(12 * power * times for power in (1, 10, 100, 1000) for times in (1, 2, 5))]
_MOST_MARKS = 8
_MOST_ASKED = 150  # marks a `tickInterval` may give
_UNITS = {"second": _SECOND, "minute": 60, "hour": _HOUR, "day": _DAY, "week": 7 * _DAY}
_CRITICAL, _TODAY = 7, 1  # their colours

now = datetime.now


def summary(gantt: Gantt) -> str:
    return f"Gantt of {count(gantt)} tasks"


def count(gantt: Gantt) -> int:
    return len(gantt.tasks)


def table(gantt: Gantt) -> list[list[str]]:
    return [["", "Start", "End", "State", "Section"], *(_row(gantt, task) for task in gantt.tasks)]


def _row(gantt: Gantt, task: Task) -> list[str]:
    form = _moments(gantt)
    said = [task.state, *["critical"] * task.critical, *["milestone"] * task.milestone]
    return [task.name, f"{task.start:{form}}", f"{task.end:{form}}", ", ".join(said), task.section]


def _moments(gantt: Gantt) -> str:
    """As short as tells them all."""
    moments = [moment for task in gantt.tasks for moment in (task.start, task.end)]
    whole_days = all(moment.time() == moment.min.time() for moment in moments)
    time = "" if whole_days and gantt.dated else "%H:%M:%S" if any(moment.second for moment in moments) else "%H:%M"
    return " ".join(filter(None, ["%Y-%m-%d" * gantt.dated, time]))


@dataclass(frozen=True)
class _Axis:
    start: datetime
    seconds: float
    left: float
    width: float

    def at(self, moment: datetime) -> float:
        return self.left + (moment - self.start).total_seconds() / self.seconds * self.width


def drawn(gantt: Gantt, look: Look) -> str:
    top, title = draw_title(gantt.title, look)
    today = _today(gantt)
    top, legend = _legend(gantt, top, look, today is not None)
    names = [task.name for task in gantt.tasks]
    rows = rows_of(names, [task.section for task in gantt.tasks], top + 6)
    axis = _axis(gantt, rows)
    bars = [_bar(task, y, rows, axis, look) for task, y in zip(gantt.tasks, rows.middles)]
    line = [] if today is None else [draw_line([(axis.at(today), top + 6), (axis.at(today), rows.bottom)], look.colours[_TODAY], 2)]
    parts = [title, legend, *_marks(gantt, axis, top + 6, rows.bottom, look), *draw_names(rows, names, look), *bars, *line]
    return svg_page(rows.bottom + LINE + MARGIN, parts, look)


def _colours(look: Look) -> dict[str, str]:
    return {"planned": look.colours[0], "active": look.colours[2], "done": look.soft}


def _today(gantt: Gantt) -> datetime | None:
    """Now, when it is among the days shown."""
    start, end = _ends(gantt)
    return at if gantt.dated and gantt.shows_today and start <= (at := now()) <= end else None


def _ends(gantt: Gantt) -> tuple[datetime, datetime]:
    return min(task.start for task in gantt.tasks), max(task.end for task in gantt.tasks)


def _legend(gantt: Gantt, top: float, look: Look, shows_today: bool) -> tuple[float, str]:
    """What the colours say, when there is more than one."""
    used = {task.state for task in gantt.tasks}
    entries = [(state.capitalize(), colour, 10) for state, colour in _colours(look).items() if state in used]
    entries += [("Critical", look.colours[_CRITICAL], 3)] if any(task.critical for task in gantt.tasks) else []
    entries = (entries if len(entries) > 1 else []) + ([("Today", look.colours[_TODAY], 3)] if shows_today else [])
    return draw_legend(entries, top, look) if entries else (top, "")


def _axis(gantt: Gantt, rows: Rows) -> _Axis:
    start, end = _ends(gantt)
    seconds = (end - start).total_seconds() or _DAY
    left = rows.left + 8
    return _Axis(start, seconds, left, WIDTH - MARGIN - 12 - left)


def _bar(task: Task, y: float, rows: Rows, axis: _Axis, look: Look) -> str:
    colour, critical = _colours(look)[task.state], look.colours[_CRITICAL] if task.critical else ""
    start, end = axis.at(task.start), axis.at(task.end)
    height = rows.row * 0.6
    if task.milestone:
        return draw_diamond((start + end) / 2, y, height / 2 + 1, colour, critical or look.background)
    return draw_box(start, y - height / 2, max(end - start, 2), height, colour, 3, edge=critical)


def _marks(gantt: Gantt, axis: _Axis, top: float, bottom: float, look: Look) -> list[str]:
    parts, free = [], 0.0
    for moment, said in _asked_ticks(gantt, axis) or _ticks(axis, gantt.dated):
        x, said = axis.at(moment), written(moment, gantt.axis_format) if gantt.axis_format else said
        parts.append(draw_line([(x, top), (x, bottom)], look.grid, 1))
        if (half := text_width(said, TEXT) / 2) <= x - free:  # else the name before is in its place
            parts.append(draw_text(said, x, bottom + 14, look.soft, anchor="middle"))
            free = x + half + 6
    return parts


def _asked_ticks(gantt: Gantt, axis: _Axis) -> list[tuple[datetime, str]]:
    """Those of its `tickInterval`; none when there are too many to be told apart, or not two."""
    if gantt.tick is None:
        return []
    count, unit = gantt.tick
    step = count * _UNITS.get(unit, 30 * _DAY)
    if not 1 <= axis.seconds / step <= _MOST_ASKED:
        return []
    moments = _every_months(axis.start, count) if unit == "month" else _every(axis.start, step, gantt.first_day * _DAY if unit == "week" else 0)
    try:
        return [(moment, _said(moment, step, gantt.dated)) for moment in _until(axis, moments)]
    except (OverflowError, ValueError):  # the year 10000
        return []


def _until(axis: _Axis, moments: Iterator[datetime]) -> Iterator[datetime]:
    end = axis.start + timedelta(seconds=axis.seconds)
    return itertools.takewhile(lambda moment: moment <= end, moments)


def _ticks(axis: _Axis, dated: bool) -> list[tuple[datetime, str]]:
    if step := next((step for step in _STEPS if axis.seconds / step <= _MOST_MARKS), None):
        moments = _every(axis.start, step)
    else:
        moments = _every_months(axis.start, next(step for step in _MONTHS if axis.seconds / _DAY / 30 / step <= _MOST_MARKS))
        step = 30 * _DAY if (axis.seconds / _DAY / 30) <= 12 * _MOST_MARKS else 365 * _DAY
    return [(moment, _said(moment, step, dated)) for moment in _until(axis, moments)]


def _every(start: datetime, step: float, after: float = 0) -> Iterator[datetime]:
    """Round ones: from the first Monday there was, or so many seconds `after`."""
    origin = datetime.min + timedelta(seconds=after)
    first = math.ceil((start - origin) / timedelta(seconds=step))
    return (origin + (first + n) * timedelta(seconds=step) for n in itertools.count())


def _every_months(start: datetime, step: int) -> Iterator[datetime]:
    months = 12 * start.year + start.month - 1 + (start > start.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
    first = math.ceil(months / step) * step
    return (datetime((first + n) // 12, (first + n) % 12 + 1, 1) for n in itertools.count(0, step))


def _said(moment: datetime, step: float, dated: bool) -> str:
    if step >= 365 * _DAY:
        return f"{moment.year}"
    if step >= 28 * _DAY:
        return f"{moment:%b %Y}"
    if step >= _DAY or dated and moment.time() == moment.min.time():
        return f"{moment.day} {moment:%b}"
    if step >= 60:
        return f"{moment:%H:%M}"
    return f"{moment:%H:%M:%S}" if step >= _SECOND else f"{moment.second + moment.microsecond / 1e6:g} s"
