"""The commits of a history over time: how many in each day, week or month, for a bar one jumps from."""

from __future__ import annotations

import collections
import datetime
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass

_DAYS, _WEEKS = 90, 730  # a history up to so many days is told by days, then by weeks, then by months
_EARLIEST = 315532800  # 1980: a broken clock's 1970 would squeeze the others into one bar
_DAY = datetime.timedelta(days=1)


@dataclass(frozen=True)
class Period:
    first: datetime.date
    name: str
    commits: int

    def end(self, after: Period) -> int:
        """The last second before the period `after`, the next one."""
        return int(datetime.datetime.combine(after.first, datetime.time()).timestamp()) - 1


@dataclass(frozen=True)
class Timeline:
    unit: str  # "day", "week" or "month"
    periods: tuple[Period, ...]  # with those of no commit in between

    def places(self) -> list[float]:
        """Where each period is: the year of a month (2024.5), or how many days or weeks ago."""
        if self.unit == "month":
            return [period.first.year + (period.first.month - 0.5) / 12 for period in self.periods]
        return [float(index - len(self.periods) + 1) for index in range(len(self.periods))]

    def width(self) -> float:
        return 1 / 12 if self.unit == "month" else 1.0


def timeline(times: Iterable[int], now: float | None = None) -> Timeline:
    latest = (time.time() if now is None else now) + 86400
    days = collections.Counter(datetime.date.fromtimestamp(each) for each in times if _EARLIEST <= each <= latest)
    if not days:
        return Timeline("day", ())
    first, last = min(days), max(days)
    span = (last - first).days
    unit = "day" if span <= _DAYS else "week" if span <= _WEEKS else "month"
    counts = collections.Counter()
    for day, commits in days.items():
        counts[_start(day, unit)] += commits
    return Timeline(unit, tuple(Period(start, _name(start, unit), counts[start]) for start in _starts(first, last, unit)))


def named_time(text: str) -> tuple[int, str] | None:
    """The last second of the day or the month that `text` is (2025-11-03, 2025-11), and its name."""
    found = re.fullmatch(r"(\d{4}-\d\d)(-\d\d)?", text.strip(), re.ASCII)
    if found is None:
        return None
    unit = "day" if found[2] else "month"
    try:
        first = datetime.date.fromisoformat(found[1] + (found[2] or "-01"))
        after = _start(first + {"day": 1, "month": 31}[unit] * _DAY, unit)
        return int(datetime.datetime.combine(after, datetime.time()).timestamp()) - 1, _name(first, unit)
    except (ValueError, OverflowError, OSError):  # no such day, or one the system cannot count to
        return None


def _start(day: datetime.date, unit: str) -> datetime.date:
    if unit == "month":
        return day.replace(day=1)
    return day - day.weekday() * _DAY if unit == "week" else day


def _starts(first: datetime.date, last: datetime.date, unit: str) -> Iterable[datetime.date]:
    start = _start(first, unit)
    while start <= last:
        yield start
        start = _start(start + {"day": 1, "week": 7, "month": 31}[unit] * _DAY, unit)


def _name(start: datetime.date, unit: str) -> str:
    if unit == "month":
        return start.strftime("%B %Y")
    return f"{'the week of ' if unit == 'week' else ''}{start.isoformat()}"
