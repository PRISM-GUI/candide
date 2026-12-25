"""gantt: tasks with their dates, one after another or at the same time."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Gantt, Task
from candide.core.mermaid.moments import Dates, dates_as, is_length, later
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^gantt$")
MOST_TASKS = 200
_MOST_DAYS = 5_000  # looked at in one task, for those left out
_LOOKS = ("topAxis", "displayMode", "click")
_OF_THE_AXIS = ("axisFormat", "tickInterval", "todayMarker", "weekday")
_TICK = re.compile(r"([1-9]\d{0,5})(second|minute|hour|day|week|month)")  # of milliseconds, there would be too many
_LONGEST_FORMAT = 60
_MARKS = ("active", "done", "crit", "milestone", "vert")
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class _Line:
    line: int
    name: str
    section: str
    marks: frozenset[str]
    id: str
    start: str  # "" when it starts as the one before ends
    end: str


@dataclass(frozen=True)
class _Calendar:
    dates: Dates
    form: str
    days_off: frozenset[int]  # of the week
    dates_off: frozenset[date]
    whole_end: bool  # an end date is the last day, not the one after

    def is_off(self, day: datetime) -> bool:
        return day.weekday() in self.days_off or day.date() in self.dates_off


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, section, tasks, told, axis = "", "", [], {"dateFormat": (lines[0][0], "YYYY-MM-DD")}, {}
    for line, stmt in bare_lines(lines[1:]):
        word, _, rest = stmt.partition(" ")
        if is_aside(stmt) or word in _LOOKS:
            continue
        if word == "title":
            title = short_label(rest)
        elif word == "section":
            section = short_label(rest)
        elif word in ("dateFormat", "excludes", "weekend", "inclusiveEndDates"):
            told[word] = line, rest.strip()
        elif word in _OF_THE_AXIS:
            axis[word] = rest.strip()
        elif ":" in stmt:
            tasks.append(_task_line(stmt, line, section))
        else:
            b.error(line, f"cannot read this line: {stmt!r}")
    if len(tasks) > MOST_TASKS:
        b.error(tasks[MOST_TASKS].line, f"a gantt has at most {MOST_TASKS} tasks")
    if calendar := _calendar(b, told):
        b.chart = Gantt(title, _placed(b, tasks[:MOST_TASKS], calendar), calendar.dates.dated, *_axis(axis))
    if not tasks and not b.errors:
        b.error(lines[0][0], "nothing to draw: a gantt needs lines such as Write it :2026-01-05, 3d")


def _axis(told: dict[str, str]) -> tuple[str, tuple[int, str] | None, int, bool]:
    """How its marks are written, what is between two of them, a week's first day, and whether today is shown. What cannot be
    read is left out, as Mermaid does."""
    tick, day = _TICK.fullmatch(told.get("tickInterval", "")), told.get("weekday", "").lower()
    first_day = _DAYS.index(day) if day in _DAYS else 6
    return told.get("axisFormat", "")[:_LONGEST_FORMAT], tick and (int(tick[1]), tick[2]), first_day, told.get("todayMarker") != "off"


def _calendar(b: Builder, told: dict[str, tuple[int, str]]) -> _Calendar | None:
    line, form = told["dateFormat"]
    dates = dates_as(form)
    if dates is None:
        b.error(line, f"cannot read dates written as {short_label(form)!r}; one that is read: YYYY-MM-DD HH:mm")
        return None
    weekend = (4, 5) if told.get("weekend", (0, ""))[1] == "friday" else (5, 6)
    days, dates_off = set(), set()
    line, words = told.get("excludes", (0, ""))
    for word in filter(None, re.split(r"[\s,]+", words.lower())):
        if word == "weekends":
            days.update(weekend)
        elif word in _DAYS:
            days.add(_DAYS.index(word))
        elif day := dates.read(word):
            dates_off.add(day.date())
        else:
            b.error(line, f"cannot leave out {short_label(word)!r}: weekends, the name of a day, or a date as {short_label(form)} says")
            return None
    return _Calendar(dates, short_label(form), frozenset(days), frozenset(dates_off), "inclusiveEndDates" in told)


def _task_line(stmt: str, line: int, section: str) -> _Line:
    name, _, data = stmt.partition(":")
    parts = [part.strip() for part in data.split(",")]
    marks = []
    while parts and parts[0] in _MARKS:
        marks.append(parts.pop(0))
    id = parts.pop(0) if len(parts) > 2 else ""
    start = parts.pop(0) if len(parts) > 1 else ""
    return _Line(line, short_label(name), section, frozenset(marks), id, start, ", ".join(parts))


Placed = dict[str, tuple[datetime, datetime]]  # by the task's id


def _placed(b: Builder, tasks: list[_Line], calendar: _Calendar) -> tuple[Task, ...]:
    """Each with its dates; one may come after a task written further down."""
    placed: Placed = {}
    done: dict[int, Task] = {}
    waiting = list(range(len(tasks)))
    known = {task.id for task in tasks if task.id}
    while waiting:
        left = [at for at in waiting if not _place(b, tasks, at, calendar, placed, done, known)]
        if len(left) == len(waiting):
            b.error(tasks[left[0]].line, "this task waits for one that waits for it")
            break
        waiting = left
    return tuple(done[at] for at in sorted(done))


def _place(b: Builder, tasks: list[_Line], at: int, calendar: _Calendar, placed: Placed, done: dict[int, Task], known: set[str]) -> bool:
    """Whether nothing more is to be known about the task: it has its dates, or its mistake is said."""
    task = tasks[at]
    waits_for = [*_named("after", task.start), *_named("until", task.end)]
    if unknown := [id for id in waits_for if id not in known]:
        b.error(task.line, f"no task has the id {short_label(unknown[0])!r}")
        return _lost(task, at, placed, done)
    if any(id not in placed for id in waits_for) or not task.start and at and at - 1 not in done:
        return False
    try:
        start = _start(task, done.get(at - 1), calendar, placed)
        end = _end(task, start, calendar, placed)
    except ValueError as error:
        b.error(task.line, str(error))
        return _lost(task, at, placed, done)
    if task.id:
        placed[task.id] = start, end
    state = "done" if "done" in task.marks else "active" if "active" in task.marks else "planned"
    done[at] = Task(task.name, task.section, start, end, state, "crit" in task.marks, not task.marks.isdisjoint(("milestone", "vert")))
    return True


_NOWHEN = datetime(2000, 1, 1)


def _lost(task: _Line, at: int, placed: Placed, done: dict[int, Task]) -> bool:
    """A task with a mistake: those that follow it are read all the same, for their own."""
    placed[task.id] = _NOWHEN, _NOWHEN
    done[at] = Task(task.name, task.section, _NOWHEN, _NOWHEN)
    return True


def _named(word: str, said: str) -> list[str]:
    """The ids of `after a b`, or `until a`."""
    first, *ids = said.split() or [""]
    return ids if first == word else []


def _start(task: _Line, before: Task | None, calendar: _Calendar, placed: Placed) -> datetime:
    if after := _named("after", task.start):
        return max(placed[id][1] for id in after)
    if task.start:
        if start := calendar.dates.read(task.start):
            return start
        raise ValueError(f"{short_label(task.start)!r} is neither a date as {calendar.form} says, nor \"after\" the id of a task")
    if before is None:
        raise ValueError("the first task needs its start: 2026-01-05, 3d")
    return before.end


def _end(task: _Line, start: datetime, calendar: _Calendar, placed: Placed) -> datetime:
    if until := _named("until", task.end):
        end = min(placed[id][0] for id in until)
    elif end := calendar.dates.read(task.end):
        end += timedelta(days=calendar.whole_end)
    elif is_length(task.end):
        end = _without_days_off(start, later(start, task.end), calendar)
    else:
        raise ValueError(f"{short_label(task.end)!r} is neither a length such as 3d, nor a date as {calendar.form} says")
    if end < start:
        raise ValueError("this task ends before it starts")
    return end


def _without_days_off(start: datetime, end: datetime | None, calendar: _Calendar) -> datetime:
    """The end, later by each day off on the way."""
    if end is None:
        raise ValueError("this task lasts too long")
    if not calendar.days_off and not calendar.dates_off:
        return end
    day = start
    for _ in range(_MOST_DAYS):
        if day >= end:
            return end
        end += timedelta(days=calendar.is_off(day))
        day += timedelta(days=1)
    raise ValueError("this task lasts too long, or no day is left to work on")
