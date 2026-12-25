"""The commits of a history over time: how many in each day, week or month, for a bar one jumps from."""

from __future__ import annotations

import collections
import datetime
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

_DAYS, _WEEKS = 90, 730  # a history up to so many days is told by days, then by weeks, then by months
_EARLIEST = 315532800  # 1980: a broken clock's 1970 would squeeze the others into one bar
_MOST_NAMED = 3  # authors
_DAY = datetime.timedelta(days=1)


class Made(NamedTuple):
    """A commit: when, in seconds since 1970, and by whom."""

    time: int
    author: str


def by_author(made: Iterable[Made]) -> list[tuple[str, int]]:
    """How many commits each made, the busiest first."""
    return collections.Counter(commit.author for commit in made).most_common()


def days_of(made: Iterable[Made]) -> tuple[str, str] | None:
    """The day of the oldest and of the newest."""
    times = [commit.time for commit in made]
    return (_day(min(times)), _day(max(times))) if times else None


def _day(at: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(at))


def churn_text(made: list[Made]) -> str:
    """`7 commits by Ann (4), Bob (2) and 1 other, 2024-02-01 to 2026-11-30`; nothing without a commit."""
    if not made:
        return ""
    authors, (first, last) = by_author(made), days_of(made)
    when = first if first == last else f"{first} to {last}"
    return f"{len(made)} commit{'s' if len(made) > 1 else ''} by {_named(authors)}, {when}"


def _named(authors: list[tuple[str, int]]) -> str:
    if len(authors) == 1:
        return authors[0][0]
    named = [f"{name} ({commits})" for name, commits in authors[:_MOST_NAMED]]
    if others := len(authors) - len(named):
        named.append(f"{others} other{'s' if others > 1 else ''}")
    return f"{', '.join(named[:-1])} and {named[-1]}"


@dataclass(frozen=True)
class Period:
    first: datetime.date
    name: str
    commits: int
    short: str = ""  # under its bar

    def end(self, after: Period) -> int:
        """The last second before the period `after`, the next one."""
        return int(datetime.datetime.combine(after.first, datetime.time()).timestamp()) - 1


@dataclass(frozen=True)
class Timeline:
    unit: str  # "day", "week" or "month"
    periods: tuple[Period, ...]  # with those of no commit in between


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
    return Timeline(unit, tuple(Period(start, _name(start, unit), counts[start], start.strftime("%Y-%m" if unit == "month" else "%m-%d")) for start in _starts(first, last, unit)))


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
