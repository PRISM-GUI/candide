"""A log in a tab (app.log, or any file opened as one): its entries over time, a filter, and the kinds of its messages. UI thread, but where it
is said."""

from __future__ import annotations

import datetime
import pathlib
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from typing import NamedTuple

import prism

from candide.core import log_format
from candide.core.extensions import read_all
from candide.core.log_file import PLAIN, Bar, Entry, LogFile, Pattern, Wanted
from candide.ui.file_page import FilePage

_PAGE = 200  # rows read at once
_PAGES_KEPT = 50
_MOST_AS_TEXT = 50 << 20
_ALL, _ERRORS, _WARNINGS, _INFO = "All levels", "Errors", "Warnings and worse", "Info and worse"
_LEVELS = {_ALL: "", _ERRORS: "error", _WARNINGS: "warning", _INFO: "info"}
ENTRIES, PATTERNS = "Entries", "Kinds of messages"
_GUESSED, _PLAIN = "The format found", "No format"
# Told apart on light and dark.
_COLOURS = {"error": "#d9434e", "warning": "#d98e1f", "info": "#3f8ed8", "debug": "#8b8f9c", "": "#8b8f9c"}
_HOW = "Words, or a regular expression such as timeout|refused. Small letters match capitals too; the lines under an entry, a traceback, count."
_HEADS = {ENTRIES: ("Time", "Level", "Source", "Message"), PATTERNS: ("Entries", "Level", "First line", "Message")}
_FIELDS = ("at", "level", "source", "message")
_MESSAGE = 3


class LogRows:
    """What prism.table_field reads: the entries, or the kinds of messages."""

    def __init__(self) -> None:
        self.log: LogFile | None = None
        self.patterns: list[Pattern] | None = None  # None: the entries are shown
        self._read: OrderedDict[int, list[Entry]] = OrderedDict()

    def show(self, log: LogFile | None, patterns: list[Pattern] | None = None) -> None:
        self.log, self.patterns = log, patterns
        self._read.clear()

    def column_count(self) -> int:
        return len(_FIELDS)

    def row_count(self) -> int:
        return 0 if self.log is None else self.log.count if self.patterns is None else len(self.patterns)

    def header(self, col: int) -> str:
        return _HEADS[ENTRIES if self.patterns is None else PATTERNS][col]

    def align_right(self, col: int) -> bool:
        return self.patterns is not None and col in (0, 2)

    def column_width(self, col: int) -> float:
        return (190.0, 80.0, self._source_width(), 400.0)[col] if self.patterns is None else (80.0, 80.0, 90.0, 400.0)[col]

    def sorted_rows(self, col: int, descending: bool) -> list[int]:
        if self.patterns is None:
            return self.log.order(_FIELDS[col], descending)
        key = (lambda p: p.count, lambda p: _badness(p.level), lambda p: p.first, lambda p: p.text)[col]
        return sorted(range(len(self.patterns)), key=lambda row: key(self.patterns[row]), reverse=descending)

    def cell_text(self, row: int, col: int) -> str:
        if self.patterns is not None:
            return _cells_of_pattern(self.patterns[row])[col] if row < len(self.patterns) else ""
        entry = self.entry(row)
        return "" if entry is None else (said_time(entry.at), entry.level, entry.source, entry.message)[col]

    def entry(self, row: int) -> Entry | None:
        page = self._page(row // _PAGE)
        return page[row % _PAGE] if row % _PAGE < len(page) else None

    def _source_width(self) -> float:
        longest = max((len(entry.source) for entry in self._page(0)[:50]), default=0)
        return min(260.0, 24 + 8.0 * max(longest, len("Source")))

    def _page(self, number: int) -> list[Entry]:
        if self.log is None:
            return []
        if number not in self._read:
            self._read[number] = self.log.rows(number * _PAGE, _PAGE)
            if len(self._read) > _PAGES_KEPT:
                self._read.popitem(last=False)
        self._read.move_to_end(number)
        return self._read[number]


class _Read(NamedTuple):
    log: LogFile
    titles: dict[str, str]  # of the formats, and their names
    wrong: list[tuple[str, str]]  # the user's formats that cannot be used, each with why

    def close(self) -> None:
        self.log.close()


class LogPage(FilePage):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        self.opens_as_text = _opens_as_text(window.core.workspace.root / path)
        make, self.rows = self._make, LogRows()
        self._titles: dict[str, str] = {}
        self._wrong: list[tuple[str, str]] = []
        self._failed = ""  # why the file, which changed, is not read again: what it was is shown
        self._is_reading = self._has_changed = False
        self._pattern = ""
        self.words = make("words", prism.text_field("", placeholder="Filter\u2026  timeout|refused", tooltip=_HOW))
        self.level = make("level", prism.choice(list(_LEVELS), _ALL))
        self.view = make("view", prism.choice([ENTRIES, PATTERNS], ENTRIES))
        self.format = make("format", prism.choice([_GUESSED, _PLAIN], _GUESSED))
        self.only = make("only", prism.button("", primary=False, tooltip="Show the others again"))
        self.has_only = make("has_only", prism.field(False))
        self.chart = make("chart", prism.plot_field())
        self.has_times = make("has_times", prism.field(False))
        self.table = make("table", prism.table_field(self.rows))
        self.detail = window.new_document("")  # all the lines of the entry selected
        self.has_detail = make("has_detail", prism.field(False))
        self.words.on_submit(lambda _text: self._ask())
        self.level.observe(lambda _name: self._ask())
        self.view.observe(lambda _name: self._ask())
        self.format.observe(lambda _name: self.read())
        self.only.observe(lambda _clicks: self._show_only(""))
        self.table.observe_selection(self._selected)
        self.table.observe_activate(self._opened_row)
        self.read()

    def close(self) -> None:
        super().close()
        if (log := self.rows.log) is not None:
            self.rows.show(None)
            self._worker.submit(log.close)

    def build(self, vb) -> None:
        vb.vstack(
            lambda: (
                self.head(vb),
                vb.hstack(lambda: [vb.widget(each) for each in (self.words, self.level, self.view, self.format)]),
                vb.visible_if(self.has_only, lambda: vb.widget(self.only)),
                vb.split([lambda: vb.visible_if(self.has_times, lambda: vb.canvas(self.chart)), lambda: self._entries(vb)], sizes=[3, 7], vertical=True),
            )
        )

    def _entries(self, vb) -> None:
        vb.table(self.table, stretch=_MESSAGE)
        vb.visible_if(self.has_detail, lambda: vb.log_view(self.detail))

    def read(self) -> None:
        """Again when the file changed; once more after that when it changed meanwhile."""
        if self._is_reading:
            self._has_changed = True
            return
        self._is_reading = True
        path, title = self.w.core.workspace.root / self.path, self.format.value
        self.later(lambda: _read(path, title), self._opened)

    def _opened(self, done: Future) -> None:
        self._is_reading = False
        if (error := done.exception()) is not None:
            self._failed = str(error)
            self.note.value = f"Not shown: {error}" if self.rows.log is None else f"As it was before, not read again: {error}"
        else:
            self._failed = ""
            log, self._titles, self._wrong = done.result()
            old = self.rows.log
            self.rows.show(log)
            if old is not None:
                self._worker.submit(old.close)
            self.format.options = [_GUESSED, *sorted(self._titles), _PLAIN]
            self._ask()
        if self._has_changed:
            self._has_changed = False
            self.read()

    def _wanted(self) -> Wanted:
        return Wanted(self.words.value, _LEVELS[self.level.value], self._pattern)

    def _ask(self) -> None:
        log, wanted, kinds = self.rows.log, self._wanted(), self.view.value == PATTERNS
        if log is not None:
            self.later(lambda: (log.show(wanted), log.bars(), log.levels(), log.patterns() if kinds else None), lambda done: self._answered(log, done))

    def _answered(self, log: LogFile, done: Future) -> None:
        if log is not self.rows.log:
            return
        if (error := done.exception()) is not None:
            self.note.value = f"Not filtered: {error}"
            return
        _count, (step, bars), levels, patterns = done.result()
        self.rows.show(log, patterns)
        self.table.sort = None
        self.table.selection = []
        self.has_detail.value = False
        self.table.refresh()
        self.note.value = self._said(log, levels)
        self._draw(log, step, bars)

    def _said(self, log: LogFile, levels: dict[str, int]) -> str:
        title = next((title for title, name in self._titles.items() if name == log.format), "no known format")
        count = f"{log.count:,} entries" if log.count == log.entries else f"{log.count:,} of {log.entries:,} entries"
        bad = [f"{levels[level]:,} {word if levels[level] > 1 else word[:-1]}" for level, word in (("error", "errors"), ("warning", "warnings")) if levels.get(level)]
        wrong = [f"{file} is left out: {why}" for file, why in self._wrong]
        return " \u00b7 ".join([*([f"As it was before, not read again: {self._failed}"] if self._failed else []), title, count, *bad, *wrong])

    def _draw(self, log: LogFile, step: float, bars: list[Bar]) -> None:
        self.has_times.value = log.first is not None and log.first != log.last
        if not self.has_times.value:
            return
        self.chart.set_date_axis(not _since_start(log))
        self.chart.replace_series([(xs, ys, _COLOURS[level]) for level, xs, ys in curves(log.first, log.last, step, bars)])
        self.chart.set_labels(x=f"entries each {_said_step(step)}{', by the seconds since the start' if _since_start(log) else ''}", y="")
        self.chart.reset_view()

    def _selected(self, rows: list[int]) -> None:
        entry = self.rows.entry(rows[0]) if rows and self.rows.patterns is None else None
        self.has_detail.value = entry is not None
        if entry is not None:
            self.detail.set_text(self.rows.log.text(entry.line))
        self.chart.cursors = None if entry is None or entry.at is None else (_seconds(entry.at), None)

    def _opened_row(self, row: int) -> None:
        """A kind of messages: its entries. An entry: its line in the file."""
        if self.rows.patterns is not None:
            self._show_only(self.rows.patterns[row].text)
        elif (entry := self.rows.entry(row)) is not None and self.opens_as_text:
            self.w._open(self.path)
            if (document := self.w._documents.get(self.path)) is not None:
                document.jump_to(entry.line - 1, 0)

    def _show_only(self, pattern: str) -> None:
        self._pattern = pattern
        self.only.text = f"\u00d7  Only: {pattern}" if pattern else ""
        self.has_only.value = bool(pattern)
        if pattern and self.view.value != ENTRIES:
            self.view.value = ENTRIES  # which asks
        else:
            self._ask()


def _opens_as_text(path: pathlib.Path) -> bool:
    """Not one that is packed, nor one too large for an editor."""
    try:
        return path.suffix.lower() != ".gz" and path.stat().st_size <= _MOST_AS_TEXT
    except OSError:
        return False


def _read(path: pathlib.Path, title: str) -> _Read:
    """On the worker."""
    formats, wrong = read_all("logs", log_format.make)
    titles = {each.title: name for name, each in formats.items()}
    return _Read(LogFile(path, formats, PLAIN if title == _PLAIN else titles.get(title, "")), titles, wrong)


def curves(first: datetime.datetime, last: datetime.datetime, step: float, bars: list[Bar]) -> list[tuple[str, list[float], list[int]]]:
    """Of each level, the worst last, to be over the others: its entries in every step, those without one too."""
    counts = {(bar.level, round(_seconds(bar.at) / step)): bar.count for bar in bars}
    steps = range(int(_seconds(first) // step), int(_seconds(last) // step) + 1)
    xs = [(at + 0.5) * step for at in steps]
    levels = [level for level in ("", "debug", "info", "warning", "error") if any(bar.level == level for bar in bars)]
    return [(level, xs, [counts.get((level, at), 0) for at in steps]) for level in levels]


def said_time(at: datetime.datetime | None) -> str:
    if at is None:
        return ""
    if at.year == 1970:  # since a start
        return f"{_seconds(at):.3f} s"
    return at.isoformat(" ", "milliseconds" if at.microsecond else "seconds")


def _since_start(log: LogFile) -> bool:
    return log.first.year == 1970


def _seconds(at: datetime.datetime) -> float:
    return at.replace(tzinfo=datetime.timezone.utc).timestamp()


def _said_step(step: float) -> str:
    for unit, seconds in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
        if step >= seconds:
            return unit if step == seconds else f"{step / seconds:g} {unit}s"
    return f"{step * 1000:g} ms"


def _badness(level: str) -> int:
    return log_format.LEVELS.index(level) if level else len(log_format.LEVELS)


def _cells_of_pattern(pattern: Pattern) -> tuple[str, ...]:
    return f"{pattern.count:,}", pattern.level, f"{pattern.first:,}", pattern.text
