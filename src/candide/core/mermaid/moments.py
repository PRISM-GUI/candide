"""Dates as a gantt's `dateFormat` reads them (day.js's letters) and its `axisFormat` writes them (d3's), and lengths of time
such as `3d`."""

import calendar
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_PARTS = {  # what each run of letters matches, and the part of a date it gives
    "YYYY": (r"(\d{4})", "year", int),
    "YY": (r"(\d{2})", "year", lambda word: 2000 + int(word)),
    "MMMM": (rf"({'|'.join(_MONTHS)})", "month", lambda word: _MONTHS.index(word.lower()) + 1),
    "MMM": (rf"({'|'.join(name[:3] for name in _MONTHS)})", "month", lambda word: [m[:3] for m in _MONTHS].index(word.lower()) + 1),
    "MM": (r"(\d{2})", "month", int),
    "M": (r"(\d{1,2})", "month", int),
    "DD": (r"(\d{2})", "day", int),
    "D": (r"(\d{1,2})", "day", int),
    "HH": (r"(\d{2})", "hour", int),
    "H": (r"(\d{1,2})", "hour", int),
    "mm": (r"(\d{2})", "minute", int),
    "m": (r"(\d{1,2})", "minute", int),
    "ss": (r"(\d{2})", "second", int),
    "s": (r"(\d{1,2})", "second", int),
    "SSS": (r"(\d{3})", "microsecond", lambda word: 1000 * int(word)),
}
_STAMPS = {"X": 1, "x": 1000}  # a number of seconds, or of milliseconds, since 1970
_RUN = re.compile(r"([A-Za-z])\1*|[^A-Za-z]")
_ANY_DAY = {"year": 2000, "month": 1, "day": 1}
_LAST_YEAR = 9000
_LENGTH = re.compile(r"(\d{1,9}(?:\.\d{1,9})?)(ms|[smhdwMy])", re.ASCII)
_UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}


@dataclass(frozen=True)
class Dates:
    read: Callable[[str], datetime | None]
    dated: bool  # whether they name a day, not only a time


def dates_as(form: str) -> Dates | None:
    """None when the format holds letters that are not read."""
    if form in _STAMPS:
        return Dates(lambda word: _from_stamp(word, _STAMPS[form]), True)
    runs = [m.group() for m in _RUN.finditer(form)]
    known = [_PARTS[run] for run in runs if run in _PARTS]
    kinds = [kind for _pattern, kind, _value in known]
    if not kinds or len(set(kinds)) < len(kinds) or any(run.isalpha() and run not in _PARTS and run != "T" for run in runs):
        return None
    pattern = re.compile("".join(_PARTS[run][0] if run in _PARTS else re.escape(run) for run in runs), re.IGNORECASE | re.ASCII)

    def read(word: str) -> datetime | None:
        m = pattern.fullmatch(word)
        try:
            return m and datetime(**{**_ANY_DAY, **{kind: value(part) for (_, kind, value), part in zip(known, m.groups())}})
        except ValueError:  # the 31st of February
            return None

    return Dates(read, not {"month", "day"}.isdisjoint(kinds) or "year" in kinds)


def _from_stamp(word: str, parts: int) -> datetime | None:
    if not re.fullmatch(r"\d{1,14}", word, re.ASCII):
        return None
    seconds = int(word) / parts
    return datetime(1970, 1, 1) + timedelta(seconds=seconds) if seconds < (_LAST_YEAR - 1970) * 365 * _UNITS["d"] else None


_WEEK = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_LETTER = re.compile(r"%([-_0]?)([a-zA-Z%])")
_WORDS: dict[str, Callable[[datetime], str]] = {  # whatever the language of the computer
    "a": lambda at: _WEEK[at.weekday()][:3], "A": lambda at: _WEEK[at.weekday()],
    "b": lambda at: _MONTHS[at.month - 1][:3].capitalize(), "B": lambda at: _MONTHS[at.month - 1].capitalize(),
    "p": lambda at: "AM" if at.hour < 12 else "PM", "%": lambda _at: "%",
}
_NUMBERS: dict[str, tuple[int, str, Callable[[datetime], int]]] = {  # digits, what fills them, the number
    "d": (2, "0", lambda at: at.day), "e": (2, " ", lambda at: at.day), "H": (2, "0", lambda at: at.hour),
    "I": (2, "0", lambda at: at.hour % 12 or 12), "j": (3, "0", lambda at: at.timetuple().tm_yday), "L": (3, "0", lambda at: at.microsecond // 1000),
    "m": (2, "0", lambda at: at.month), "M": (2, "0", lambda at: at.minute), "S": (2, "0", lambda at: at.second),
    "V": (2, "0", lambda at: at.isocalendar().week), "W": (2, "0", lambda at: (at.timetuple().tm_yday + 6 - at.weekday()) // 7),
    "U": (2, "0", lambda at: (at.timetuple().tm_yday + 6 - (at.weekday() + 1) % 7) // 7),
    "y": (2, "0", lambda at: at.year % 100), "Y": (4, "0", lambda at: at.year), "q": (1, "", lambda at: (at.month + 2) // 3),
}


def written(moment: datetime, form: str) -> str:
    """https://d3js.org/d3-time-format; a letter that is not known stays."""

    def part(match: re.Match) -> str:
        fill, letter = match.groups()
        if letter in _WORDS:
            return _WORDS[letter](moment)
        if letter not in _NUMBERS:
            return match[0]
        digits, usual, number = _NUMBERS[letter]
        said, filled = str(number(moment)), {"-": "", "_": " ", "0": "0"}.get(fill, usual)
        return said.rjust(digits, filled) if filled else said

    return _LETTER.sub(part, form).strip()


def is_length(word: str) -> bool:
    return _LENGTH.fullmatch(word) is not None


def later(start: datetime, length: str) -> datetime | None:
    """None when it is no length, or ends in a year too far."""
    m = _LENGTH.fullmatch(length)
    if m is None:
        return None
    count, unit = float(m[1]), m[2]
    try:
        end = _months_later(start, round(count * (12 if unit == "y" else 1))) if unit in "My" else start + timedelta(seconds=count * _UNITS[unit])
    except (ValueError, OverflowError):
        return None
    return end if end.year <= _LAST_YEAR else None


def _months_later(start: datetime, months: int) -> datetime:
    years, month = divmod(start.month - 1 + months, 12)
    year = start.year + years
    if year > _LAST_YEAR:
        raise ValueError
    return start.replace(year=year, month=month + 1, day=min(start.day, calendar.monthrange(year, month + 1)[1]))
