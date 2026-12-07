"""Raw tool output to coloured lines with links, appended to a PRISM document."""

import pathlib
from collections.abc import Callable

import prism

from candide.core.output import OutputEvent
from candide.ui.console_links import find_links

# simplify: the panel keeps its last lines only; a log file would hold more.
MAX_LINES = 5000
TONE_STYLE = {"muted": "dim", "error": "ansi_bright_red", "warning": "ansi_bright_yellow"}

Span = tuple


def _byte_offset(text: str, index: int) -> int:
    return len(text[:index].encode())


def _overlaps_link(start: int, end: int, spans: list[Span]) -> bool:
    return any(s[2] == "link" and start < s[1] and s[0] < end for s in spans)


def _link_spans(text: str, spans: list[Span], links) -> list[Span]:
    found = [
        (_byte_offset(text, start), _byte_offset(text, end), "link", target)
        for start, end, target in links
    ]
    return [s for s in found if not _overlaps_link(s[0], s[1], spans)]


def _tone_spans(text: str, spans: list[Span], tone: str) -> list[Span]:
    style = TONE_STYLE.get(tone)
    has_colour = any(s[2].startswith("ansi_") for s in spans)
    return [(0, len(text.encode()), style)] if style and not has_colour else []


class ConsoleLog:
    """Writes one console's lines into `document`; one decoder per run keeps colour across batches."""

    def __init__(
        self, document, bases: Callable[[], list[pathlib.Path]], root: pathlib.Path
    ) -> None:
        self._document = document
        self._bases = bases
        self._root = root
        self._decoder = prism.AnsiDecoder()

    def apply(self, event: OutputEvent) -> None:
        if event.kind == "start":
            self._decoder = prism.AnsiDecoder()
            self._document.clear()
            command = f"$ {event.title}"
            self._append([(command, [(0, len(command.encode()), "dim")])])
        elif event.kind == "lines":
            self.write(list(event.lines))
        else:
            self.write([event.summary], event.tone)

    def write(self, raw_lines: list[str], tone: str = "normal") -> None:
        self._append([self._styled(raw, tone) for raw in raw_lines])

    def clear(self) -> None:
        self._document.clear()

    def _styled(self, raw: str, tone: str) -> tuple[str, list[Span]]:
        text, decoded = self._decoder.line(raw)
        decoded = list(decoded)
        links = find_links(text, self._bases(), self._root)
        spans = decoded + _link_spans(text, decoded, links)
        return text, spans + _tone_spans(text, decoded, tone)

    def _append(self, lines: list[tuple[str, list[Span]]]) -> None:
        self._document.append(lines, max_lines=MAX_LINES)
