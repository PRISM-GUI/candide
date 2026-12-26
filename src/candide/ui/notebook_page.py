"""What a notebook's cells show: a text as it reads, results as pages and logs. No window here."""

from __future__ import annotations

import base64
import binascii
import hashlib
import itertools
import json
import re
import urllib.parse
from collections.abc import Callable, Iterable
from html.parser import HTMLParser
from typing import NamedTuple

from candide.core import plotly_svg
from candide.core.ansi import strip_ansi
from candide.core.formulas import picture as formula_picture
from candide.core.formulas import escaped, readable
from candide.core.page_drawings import with_drawings
from candide.core.notebook import source_of, text_of
from candide.core.plotly_figure import MIME as PLOTLY

PICTURE = "candide-picture:"  # begins the address of one that is in the notebook
_PICTURES = ("image/png", "image/jpeg", "image/gif", "image/svg+xml")
_HEAD, _TAIL = 80, 20  # lines of a long text that show
_WIDEST = 2000  # characters of a line
_MOST_HTML = 500_000
_MOST_ROWS, _MOST_COLUMNS = 100, 40
_AS_PICTURE = {  # what to run for a chart that only a browser draws, by what its result has
    PLOTLY: '`fig.show("png")` shows it here, with the package kaleido',
    "vegaEmbed": '`alt.renderers.enable("png")` shows it here, with the package vl-convert-python',
}
_ATTACHED = re.compile(r"\]\(attachment:([^)\s]+)")


class Picture(NamedTuple):
    mime: str
    data: str  # base64, an SVG's own text, or that of a Plotly figure

    def content(self) -> bytes:
        """ValueError when it is not what it says."""
        if self.mime == "image/svg+xml":
            return self.data.encode()
        if self.mime == PLOTLY:
            return plotly_svg.drawn(self.data).encode()
        try:
            return base64.b64decode(self.data)
        except binascii.Error as error:
            raise ValueError("it is damaged") from error


class Page(NamedTuple):
    text: str
    pictures: dict[str, Picture]  # by their address in the page


def text_page(cell: dict, empty: str) -> Page:
    """A text cell as it reads; `empty` for one with no words."""
    pictures: dict[str, Picture] = {}
    return Page(with_drawings(_with_attached(cell, _into(pictures)), escaped) if source_of(cell).strip() else empty, pictures)


def results_of(outputs: Iterable[dict]) -> list[tuple[str, Page]]:
    """Results in a row that are words alone make one "log", with a terminal's colours; the others one "page" of Markdown."""
    kinds = itertools.groupby(outputs, key=lambda output: "log" if _words_alone(output) else "page")
    return [(kind, _log(run) if kind == "log" else _page(run)) for kind, run in kinds]


def _log(outputs: Iterable[dict]) -> Page:
    return Page("\n".join(shortened(words, colours=True) for output in outputs if (words := _words(output))), {})


def _page(outputs: Iterable[dict]) -> Page:
    pictures: dict[str, Picture] = {}
    return Page("\n\n".join(_shown(output, _into(pictures)) for output in outputs), pictures)


def _into(pictures: dict[str, Picture]) -> Callable[[str, str], str]:
    def address(mime: str, data: str) -> str:
        name = f"{PICTURE}{hashlib.sha256(f'{mime}:{data}'.encode()).hexdigest()[:20]}"
        pictures[name] = Picture(mime, data)
        return name

    return address


def margin(cell: dict, state: str = "") -> str:
    """What stands beside a cell, as Jupyter writes it: nothing beside a text."""
    if cell["cell_type"] != "code":
        return "raw" if cell["cell_type"] == "raw" else ""
    count = cell.get("execution_count")
    return f"[{'*' if state else count if type(count) is int else ' '}]"


def _with_attached(cell: dict, picture: Callable[[str, str], str]) -> str:
    attached = cell.get("attachments")

    def address(found: re.Match) -> str:
        data = attached.get(urllib.parse.unquote(found[1])) if isinstance(attached, dict) else None
        kept = _picture_in(data) if isinstance(data, dict) else None
        return f"]({picture(*kept)}" if kept else found[0]

    return _ATTACHED.sub(address, source_of(cell))


# Results


def shortened(text: str, head: int = _HEAD, tail: int = _TAIL, colours: bool = False) -> str:
    """Its first and last lines; without a terminal's colours unless `colours`."""
    lines = text.rstrip().split("\n")
    if len(lines) > head + tail + 1:
        lines = [*lines[:head], f"[\u2026 {len(lines) - head - tail} more lines \u2026]", *lines[-tail:]]
    clean = (lambda line: line) if colours else strip_ansi
    return "\n".join(clean(line[:_WIDEST]) + ("\u2026" if len(line) > _WIDEST else "") for line in lines)


def _words_alone(output: dict) -> bool:
    """Whether nothing but plain words is known of it."""
    data = output.get("data")
    if output.get("output_type") in ("stream", "error") or not isinstance(data, dict):
        return True
    if _picture_in(data) is not None or text_of(data.get("text/markdown")) or _formula_in(data) or PLOTLY in data or _how_to_see(data):
        return False
    return bool(text_of(data.get("text/plain"))) and table_of(text_of(data.get("text/html"))) is None


def _words(output: dict) -> str:
    kind, data = output.get("output_type"), output.get("data")
    if kind == "stream":
        return text_of(output.get("text"))
    if kind == "error":
        return traceback_of(output) or error_line(output)
    return text_of(data.get("text/plain")) if isinstance(data, dict) else "nothing to show"


def _shown(output: dict, picture: Callable[[str, str], str]) -> str:
    """A result that is not words alone, as Markdown."""
    data = output["data"]
    if (found := _picture_in(data)) is not None:
        return f"![{escaped(text_of(data.get('text/plain')).strip().partition(chr(10))[0][:80]) or 'picture'}]({picture(*found)})"
    if (table := table_of(text_of(data.get("text/html")))) is not None:
        return table
    if (figure := _figure_in(data)) is not None:
        return f"![{escaped(plotly_svg.about(figure)[:200])}]({picture(PLOTLY, json.dumps(figure))})"
    if how := _how_to_see(data):
        return f"*A chart that a browser draws.* {how}"
    if formula := _formula_in(data):
        return formula_picture(formula, escaped)
    return with_drawings(text_of(data.get("text/markdown")), escaped) or f"*{escaped(nothing_shown(data))}*"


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
    if isinstance(figure := data.get(PLOTLY), dict):
        return f"[{plotly_svg.about(figure)[:1000]}]"
    plain = text_of(data.get("text/plain"))
    text = (readable(_formula_in(data)) if not plain or plain.startswith("<") else plain) or text_of(data.get("text/markdown"))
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


def _figure_in(data: dict) -> dict | None:
    """A Plotly figure of the kinds that are drawn."""
    figure = data.get(PLOTLY)
    return figure if isinstance(figure, dict) and not plotly_svg.not_drawn(figure) else None


def _how_to_see(data: dict) -> str:
    page = text_of(data.get("text/html"))[:_MOST_HTML]
    return next((how for sign, how in _AS_PICTURE.items() if sign in data or sign in page), "")


def _formula_in(data: dict) -> str:
    """The LaTeX of a result that is one: Math's, sympy's; a table is written in it too."""
    latex = text_of(data.get("text/latex")).strip()
    return "" if "{tabular" in latex or "{longtable" in latex else latex.strip("$")


def table_of(html: str) -> str | None:
    """The first table of a result's HTML as Markdown: what pandas and its like give. None without one. A cell over several
    rows or columns is written in the first of them, the others left empty, as pandas prints one."""
    if "<table" not in html[:_MOST_HTML]:
        return None
    reader = _Table()
    reader.feed(html[:_MOST_HTML])
    rows = _laid_out(reader.rows)
    width = max(map(len, rows), default=0)
    if width == 0:
        return None
    head, *rows = [[escaped(" ".join(cell.split())) for cell in [*row, *[""] * (width - len(row))]] for row in rows]
    left = len(rows) - _MOST_ROWS
    lines = [head, ["---"] * width, *rows[:_MOST_ROWS]]
    note = [f"\n*{left} more rows*"] if left > 0 else []
    return "\n".join([*(f"| {' | '.join(line)} |" for line in lines), *note])


class _Cell:
    def __init__(self, attributes: dict[str, str | None]):
        self.text = ""
        self.rows, self.columns = _over(attributes.get("rowspan")), min(_over(attributes.get("colspan")), _MOST_COLUMNS)


def _over(said: str | None) -> int:
    return max(int(said), 1) if said is not None and re.fullmatch(r"[0-9]{1,6}", said) else 1


def _laid_out(rows: list[list[_Cell]]) -> list[list[str]]:
    """Each row's texts by column, those of a cell over several rows or columns empty but the first."""
    out: list[list[str]] = []
    taken: dict[int, int] = {}  # by column: in how many rows still, from a cell above
    for cells in rows:
        row: list[str] = []
        below = {column: left - 1 for column, left in taken.items() if left > 1}
        for cell in cells:
            while taken.get(len(row)):
                row.append("")
            if cell.rows > 1:
                below |= dict.fromkeys(range(len(row), len(row) + cell.columns), cell.rows - 1)
            row += [cell.text, *[""] * (cell.columns - 1)]
            if len(row) >= _MOST_COLUMNS:
                break
        taken = below
        out.append(row[:_MOST_COLUMNS])
    return out


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[_Cell]] = []
        self._in_cell = self._done = False

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        if tag == "tr":
            self.rows.append([])
            self._in_cell = False
        elif tag in ("td", "th") and self.rows:
            self.rows[-1].append(_Cell(dict(attrs)))
            self._in_cell = True
        elif tag == "br" and self._in_cell:
            self.rows[-1][-1].text += " "

    def handle_endtag(self, tag):
        if tag in ("td", "th", "tr"):
            self._in_cell = False
        elif tag == "table":
            self._done = True

    def handle_data(self, data):
        if self._in_cell and not self._done:
            self.rows[-1][-1].text += data
