"""A notebook as one Markdown page: each cell under a header that names it, its results below. No window here.

A cell's header is a link whose target holds a secret of this window, so the text of a notebook can neither make one nor
move one: `headers` finds the cells again in the page as PRISM read it."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import urllib.parse
from collections.abc import Callable, Collection, Iterable, Mapping
from html.parser import HTMLParser
from typing import NamedTuple

from candide.core.ansi import strip_ansi
from candide.core.notebook import outputs_of, source_of, text_of

_PICTURES = ("image/png", "image/jpeg", "image/gif", "image/svg+xml")
_HEAD, _TAIL = 80, 20  # lines of a long text that show
_WIDEST = 2000  # characters of a line
_MOST_HTML = 500_000
_MOST_ROWS, _MOST_COLUMNS = 100, 40
_ATTACHED = re.compile(r"\]\(attachment:([^)\s]+)")
_NAMES = {"code": "In", "markdown": "Text", "raw": "Raw"}


class Picture(NamedTuple):
    mime: str
    data: str  # base64, or an SVG's own text

    def content(self) -> bytes:
        """ValueError when it is not what it says."""
        if self.mime == "image/svg+xml":
            return self.data.encode()
        try:
            return base64.b64decode(self.data)
        except binascii.Error as error:
            raise ValueError("it is damaged") from error


class Page(NamedTuple):
    text: str
    pictures: dict[str, Picture]  # by their address in the page


def page_of(
    cells: Iterable[dict], language: str, secret: str, states: Mapping[int, str], as_source: Collection[int] = ()
) -> Page:
    """`states`: "running" or "waiting", by a cell's place. `as_source`: the text cells to show as they are written."""
    pictures: dict[str, Picture] = {}

    def picture(mime: str, data: str) -> str:
        address = f"{secret}:picture:{hashlib.sha256(f'{mime}:{data}'.encode()).hexdigest()[:20]}"
        pictures[address] = Picture(mime, data)
        return address

    parts = []
    for at, cell in enumerate(cells):
        parts.append(f"[{escaped(label(cell, states.get(at, '')))}]({secret}:cell:{at})")
        if cell["cell_type"] == "code":
            parts.append(_fenced(source_of(cell), language))
            shown = [_shown(output, picture) for output in outputs_of(cell)]
            if shown and shown[0].startswith("```"):
                parts.append("*Out*")  # two blocks of code with nothing between look like one
            parts += map(_quoted, shown)
        elif cell["cell_type"] == "markdown" and at not in as_source:
            parts.append(_with_attached(cell, picture))
        else:
            parts.append(_fenced(source_of(cell), "md" if cell["cell_type"] == "markdown" else ""))
    return Page("\n\n".join(parts) + "\n", pictures)


def label(cell: dict, state: str = "") -> str:
    if cell["cell_type"] != "code":
        return _NAMES.get(cell["cell_type"], "Cell")
    count = cell.get("execution_count")
    return f"In [{'*' if state else count if type(count) is int else ' '}]{f' {state}' if state else ''}"


def headers(text: str, spans: Callable[[int], list], secret: str) -> dict[int, int]:
    """The line of each cell's header, by the cell's place, in the page as it is shown. `spans(line)`: its links and styles."""
    found: dict[int, int] = {}
    for line, words in enumerate(text.split("\n")):
        if words.startswith((*_NAMES.values(), "Cell")):
            for _start, _end, style, *target in spans(line):
                at = cell_at(target[0], secret) if style == "link" and target else None
                if at is not None:
                    found.setdefault(at, line)
    return found


def cell_at(target: str, secret: str) -> int | None:
    """The cell a header's link is of; None for any other link."""
    place = target.removeprefix(f"{secret}:cell:")
    return int(place) if place != target and place.isdecimal() else None


def swallowing(cells: list[dict], found: Mapping[int, int]) -> set[int]:
    """The text cells the page's missing headers went into: a code fence or a tag they leave open."""
    lost = [at for at in range(len(cells)) if at not in found]
    return {next((before for before in range(at - 1, -1, -1) if cells[before]["cell_type"] == "markdown"), 0) for at in lost}


def escaped(text: str) -> str:
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


def _fenced(text: str, language: str = "") -> str:
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", text)), default=0))
    return f"{fence}{language}\n{text}\n{fence}" if text else f"{fence}{language}\n{fence}"


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" for line in text.split("\n"))


def _with_attached(cell: dict, picture: Callable[[str, str], str]) -> str:
    attached = cell.get("attachments")

    def address(found: re.Match) -> str:
        data = attached.get(urllib.parse.unquote(found[1])) if isinstance(attached, dict) else None
        kept = _picture_in(data) if isinstance(data, dict) else None
        return f"]({picture(*kept)}" if kept else found[0]

    return _ATTACHED.sub(address, source_of(cell))


# Results


def shortened(text: str, head: int = _HEAD, tail: int = _TAIL) -> str:
    """Its first and last lines, without a terminal's colours."""
    lines = text.rstrip("\n").split("\n")
    if len(lines) > head + tail + 1:
        lines = [*lines[:head], f"[\u2026 {len(lines) - head - tail} more lines \u2026]", *lines[-tail:]]
    return "\n".join(strip_ansi(line[:_WIDEST]) + ("\u2026" if len(line) > _WIDEST else "") for line in lines)


def _shown(output: dict, picture: Callable[[str, str], str]) -> str:
    kind = output.get("output_type")
    if kind == "stream":
        return _fenced(shortened(text_of(output.get("text"))))
    if kind == "error":
        return f"**{escaped(error_line(output))}**\n\n{_fenced(shortened(traceback_of(output)))}"
    data = output.get("data")
    if not isinstance(data, dict):
        return "*nothing to show*"
    if (found := _picture_in(data)) is not None:
        return f"![{escaped(text_of(data.get('text/plain')).strip().partition(chr(10))[0][:80]) or 'picture'}]({picture(*found)})"
    if (table := table_of(text_of(data.get("text/html")))) is not None:
        return table
    text = text_of(data.get("text/markdown")) or text_of(data.get("text/plain"))
    return _fenced(shortened(text)) if text else f"*{escaped(nothing_shown(data))}*"


def as_text(output: dict) -> str:
    """A result in words alone, for an agent."""
    kind, data = output.get("output_type"), output.get("data")
    if kind == "stream":
        return shortened(text_of(output.get("text")))
    if kind == "error":
        return f"{error_line(output)}\n{shortened(traceback_of(output))}".rstrip()
    if not isinstance(data, dict):
        return ""
    if (found := _picture_in(data)) is not None:
        return f"[a picture: {found[0]}, {len(found[1]) * 3 // 4096 + 1} kB] {shortened(text_of(data.get('text/plain')))}".rstrip()
    text = text_of(data.get("text/plain")) or text_of(data.get("text/markdown"))
    return shortened(text) if text else nothing_shown(data)


def nothing_shown(data: dict) -> str:
    return f"[a result Candide does not show: {', '.join(map(str, data))[:200]}]"


def error_line(output: dict) -> str:
    name, value = str(output.get("ename", "")), str(output.get("evalue", ""))
    return strip_ansi(f"{name}: {value}".partition("\n")[0][:300]).rstrip(": ") or "Error"


def traceback_of(output: dict) -> str:
    lines = output.get("traceback")
    return "\n".join(line for line in lines if isinstance(line, str)) if isinstance(lines, list) else ""


def _picture_in(data: dict) -> tuple[str, str] | None:
    return next(((mime, text) for mime in _PICTURES if (text := text_of(data.get(mime)))), None)


def table_of(html: str) -> str | None:
    """The first table of a result's HTML as Markdown: what pandas and its like give. None without one, or when it has cells
    over several rows or columns, which Markdown has not."""
    if "<table" not in html[:_MOST_HTML]:
        return None
    reader = _Table()
    reader.feed(html[:_MOST_HTML])
    if not reader.rows or reader.merged:
        return None
    width = min(max(map(len, reader.rows)), _MOST_COLUMNS)
    if width == 0:
        return None
    head, *rows = [[escaped(" ".join(cell.split())) for cell in [*row, *[""] * width][:width]] for row in reader.rows]
    left = len(rows) - _MOST_ROWS
    lines = [head, ["---"] * width, *rows[:_MOST_ROWS]]
    note = [f"\n*{left} more rows*"] if left > 0 else []
    return "\n".join([*(f"| {' | '.join(line)} |" for line in lines), *note])


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self.merged = False
        self._in_cell = self._done = False

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        if tag == "tr":
            self.rows.append([])
            self._in_cell = False
        elif tag in ("td", "th") and self.rows:
            self.rows[-1].append("")
            self._in_cell = True
            self.merged |= any(name in ("rowspan", "colspan") and value not in (None, "", "1") for name, value in attrs)
        elif tag == "br" and self._in_cell:
            self.rows[-1][-1] += " "

    def handle_endtag(self, tag):
        if tag in ("td", "th", "tr"):
            self._in_cell = False
        elif tag == "table":
            self._done = True

    def handle_data(self, data):
        if self._in_cell and not self._done:
            self.rows[-1][-1] += data
