"""A Mermaid gantt drawn as an SVG: a row a task, in the order of the text, over the days."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from candide.core.mermaid.model import Gantt, Task
from candide.core.svg_marks import LINE, MARGIN, WIDTH, Look, draw_box, draw_diamond, draw_legend, draw_line, draw_text, draw_title, svg_page
from candide.core.svg_rows import Rows, draw_names, rows_of

_SECOND, _HOUR, _DAY = 1, 3600, 86400
_STEPS = [  # between two marks of the axis, in seconds
    *(power * times for power in (0.001, 0.01, 0.1) for times in (1, 2, 5)), 1, 2, 5, 10, 15, 30,
    *(60 * times for times in (1, 2, 5, 10, 15, 30)), *(_HOUR * times for times in (1, 2, 3, 6, 12)), *(_DAY * times for times in (1, 2, 7, 14)),
]
_MONTHS = [1, 3, 6, *(12 * power * times for power in (1, 10, 100, 1000) for times in (1, 2, 5))]
_MOST_MARKS = 8
_CRITICAL = 7  # its colour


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
    top, legend = _legend(gantt, top, look)
    names = [task.name for task in gantt.tasks]
    rows = rows_of(names, [task.section for task in gantt.tasks], top + 6)
    axis = _axis(gantt, rows)
    bars = [_bar(task, y, rows, axis, look) for task, y in zip(gantt.tasks, rows.middles)]
    parts = [title, legend, *_marks(gantt, axis, top + 6, rows.bottom, look), *draw_names(rows, names, look), *bars]
    return svg_page(rows.bottom + LINE + MARGIN, parts, look)


def _colours(look: Look) -> dict[str, str]:
    return {"planned": look.colours[0], "active": look.colours[2], "done": look.soft}


def _legend(gantt: Gantt, top: float, look: Look) -> tuple[float, str]:
    """What the colours say, when there is more than one."""
    used = {task.state for task in gantt.tasks}
    entries = [(state.capitalize(), colour, 10) for state, colour in _colours(look).items() if state in used]
    entries += [("Critical", look.colours[_CRITICAL], 3)] if any(task.critical for task in gantt.tasks) else []
    return draw_legend(entries, top, look) if len(entries) > 1 else (top, "")


def _axis(gantt: Gantt, rows: Rows) -> _Axis:
    start, end = min(task.start for task in gantt.tasks), max(task.end for task in gantt.tasks)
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
    parts = []
    for moment, said in _ticks(axis, gantt.dated):
        x = axis.at(moment)
        parts += [draw_line([(x, top), (x, bottom)], look.grid, 1), draw_text(said, x, bottom + 14, look.soft, anchor="middle")]
    return parts


def _ticks(axis: _Axis, dated: bool) -> list[tuple[datetime, str]]:
    end = axis.start + timedelta(seconds=axis.seconds)
    if step := next((step for step in _STEPS if axis.seconds / step <= _MOST_MARKS), None):
        moments = _every(axis.start, step)
    else:
        moments = _every_months(axis.start, next(step for step in _MONTHS if axis.seconds / _DAY / 30 / step <= _MOST_MARKS))
        step = 30 * _DAY if (axis.seconds / _DAY / 30) <= 12 * _MOST_MARKS else 365 * _DAY
    return [(moment, _said(moment, step, dated)) for moment in itertools.takewhile(lambda moment: moment <= end, moments)]


def _every(start: datetime, step: float) -> Iterator[datetime]:
    """Round ones: from the first Monday there was."""
    first = math.ceil((start - datetime.min) / timedelta(seconds=step))
    return (datetime.min + (first + n) * timedelta(seconds=step) for n in itertools.count())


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
