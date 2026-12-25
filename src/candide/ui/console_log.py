"""Raw tool output to coloured lines with links, appended to a PRISM document."""

import itertools
import pathlib
import threading
from collections.abc import Callable

import prism

from candide.core.output import OutputEvent
from candide.ui.console_links import file_url_target, find_links

# simplify: the panel keeps its last lines only; a log file would hold more.
MAX_LINES = 5000
TONE_STYLE = {"muted": "dim", "error": "ansi_bright_red", "warning": "ansi_bright_yellow"}

Span = tuple


def _byte_offset(text: str, index: int) -> int:
    return len(text[:index].encode())


def _overlaps_link(start: int, end: int, spans: list[Span]) -> bool:
    return any(s[2] == "link" and start < s[1] and s[0] < end for s in spans)


def _file_links(spans: list[Span], root: pathlib.Path) -> list[Span]:
    """A tool's own (OSC 8) links as path links; a link to anything but a file is dropped, so that
    the finders can still link its text."""
    kept = []
    for span in spans:
        target = file_url_target(span[3], root) if span[2] == "link" else None
        if span[2] != "link":
            kept.append(span)
        elif target is not None:
            kept.append((*span[:3], target))
    return kept


def _link_spans(text: str, spans: list[Span], links) -> list[Span]:
    found = [
        (_byte_offset(text, start), _byte_offset(text, end), "link", target)
        for start, end, target in links
    ]
    return [s for s in found if not _overlaps_link(s[0], s[1], spans)]


def _tone_spans(text: str, spans: list[Span], tone: str) -> list[Span]:
    style = TONE_STYLE.get(tone)
    has_colour = any(s[2].startswith("ansi_") for s in spans)
    return [(0, len(text.encode()), style)] if style and text and not has_colour else []


class ConsoleLog:
    """Writes one console's lines into `document`; one decoder per run keeps colour across batches.

    Any thread: one lock orders decoding and appending, and events of a superseded run are dropped."""

    def __init__(
        self, document, bases: Callable[[], list[pathlib.Path]], root: pathlib.Path, emptied: Callable[[bool], None] = lambda _on: None
    ) -> None:
        """`emptied(on)` is told, on any thread, when the first line comes and when the last one goes."""
        self._document = document
        self._bases = bases
        self._root = root
        self._decoder = prism.AnsiDecoder()
        self._run: int | None = None
        self._lock = threading.Lock()
        self._emptied = emptied
        self._empty = True

    def apply(self, event: OutputEvent) -> None:
        with self._lock:
            if event.kind == "start":
                self._start(event)
            elif self._run in (None, event.run):
                lines, tone = (list(event.lines), "normal") if event.kind == "lines" else ([event.summary], event.tone)
                self._write(lines, tone)

    def write(self, raw_lines: list[str], tone: str = "normal") -> None:
        with self._lock:
            self._write(raw_lines, tone)

    def write_rows(self, rows: list[tuple[str, str]]) -> None:
        """Writes (text, tone) rows, a run of equal tones at a time."""
        with self._lock:
            for tone, run in itertools.groupby(rows, key=lambda row: row[1]):
                self._write([text for text, _tone in run], tone)

    def clear(self) -> None:
        with self._lock:
            self._document.clear()
            self._note(empty=True)

    def reset_colour(self) -> None:
        """Forgets a colour a line left open: what is written next starts uncoloured."""
        with self._lock:
            self._decoder = prism.AnsiDecoder()

    def _start(self, event: OutputEvent) -> None:
        self._run = event.run
        self._decoder = prism.AnsiDecoder()
        self._document.clear()
        command = f"$ {event.title}"
        self._append([(command, [(0, len(command.encode()), "dim")])])

    def _write(self, raw_lines: list[str], tone: str) -> None:
        bases = self._bases()
        for raw in raw_lines[:-MAX_LINES]:  # not shown, but a colour opened there goes on
            if "\x1b" in raw:
                self._decoder.line(raw)
        self._append([self._styled(raw, tone, bases) for raw in raw_lines[-MAX_LINES:]])

    def _styled(self, raw: str, tone: str, bases: list[pathlib.Path]) -> tuple[str, list[Span]]:
        text, decoded = self._decoder.line(raw)
        decoded = _file_links(list(decoded), self._root)
        links = find_links(text, bases, self._root)
        spans = decoded + _link_spans(text, decoded, links)
        return text, spans + _tone_spans(text, decoded, tone)

    def _append(self, lines: list[tuple[str, list[Span]]]) -> None:
        self._document.append(lines, max_lines=MAX_LINES)
        if lines:
            self._note(empty=False)

    def _note(self, empty: bool) -> None:
        if empty != self._empty:
            self._empty = empty
            self._emptied(empty)
