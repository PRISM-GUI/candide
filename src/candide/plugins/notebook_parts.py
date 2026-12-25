"""The changes of a notebook one cell at a time: as text to choose in, and the file with one of them alone, every other
byte of it as it was. Pure."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import unified_diff
from typing import NamedTuple

from candide.core import notebook as nb
from candide.core.notebook_pairs import Pair, name, pairs
from candide.core.notebook_places import cell_spans

_FIRST_WITH_NAMES = 5  # nbformat 4.5: each cell has an "id"
_FEW = 3  # lines of a cell whose text did not change, to know it by
_KINDS = {"code": "", "markdown": " (text)", "raw": " (raw)"}


class Change(NamedTuple):
    """One cell, by its place in each version; None: it is not there."""

    old: int | None
    new: int | None
    moved: bool = False


@dataclass(frozen=True)
class CellDiff:
    versions: tuple[str, str]  # the file before, and after
    pairs: tuple[Pair, ...]
    changes: tuple[Change, ...]
    text: str  # what is read of them
    places: tuple[int, ...]  # the line of `text`, from 0, where each begins

    def said(self, at: int) -> str:
        change = self.changes[at]
        return f"cell {change.new + 1}" if change.new is not None else f"the deletion of cell {change.old + 1}"

    def with_one(self, at: int) -> tuple[str, str]:
        """The file before, and with this change alone."""
        before, after = self.versions
        return before, _changed(before, after, self.pairs, self.changes[at])

    def without_one(self, at: int) -> tuple[str, str]:
        """The file after, and without this change."""
        before, after = self.versions
        back = tuple(Pair(pair.new, pair.old, pair.moved) for pair in self.pairs)
        change = self.changes[at]
        return after, _changed(after, before, back, Change(change.new, change.old, change.moved))


def cell_diff(before: str, after: str) -> CellDiff:
    """ValueError when either is no notebook."""
    old, new = nb.read(before.encode()), nb.read(after.encode())
    both = tuple(pairs(old.cells, new.cells))
    changes = tuple(_changes(old.cells, new.cells, both))
    lines, places = _beside(old, new, bool(changes)), []
    for change in changes:
        places.append(len(lines))
        lines += _as_text(old.cells, new.cells, change)
    text = "\n".join(line.replace("\r", "\N{SYMBOL FOR CARRIAGE RETURN}") for line in lines)
    return CellDiff((before, after), both, changes, f"{text}\n", tuple(places))


# What changed


def _changes(old: list[dict], new: list[dict], both: tuple[Pair, ...]) -> list[Change]:
    """In the order of the cells as they are after; one that is gone, after the one it followed."""
    kept = {pair.old: pair.new for pair in both if not pair.moved}
    gone, after = [], -1.0
    there = {pair.old for pair in both}
    for at in range(len(old)):
        after = kept.get(at, after)
        if at not in there:
            gone.append((after + 0.5, Change(at, None)))
    changed = [(pair.new, Change(*pair)) for pair in both if pair.moved or _facts(old[pair.old]) != _facts(new[pair.new])]
    added = [(at, Change(None, at)) for at in range(len(new)) if at not in {pair.new for pair in both}]
    return [change for _, change in sorted([*gone, *changed, *added], key=lambda each: each[0])]


def _facts(cell: dict) -> dict:
    """Without its name, which Jupyter gives, nor whether its text is one string or a list of lines."""
    return {**{key: value for key, value in cell.items() if key != "id"}, "source": nb.source_of(cell)}


# How it reads


def _beside(old: nb.Notebook, new: nb.Notebook, cells: bool) -> list[str]:
    rest, was = ({key: value for key, value in book.data.items() if key != "cells"} for book in (new, old))
    if rest != was:
        return ["The notebook's kernel or settings changed: they go with the whole file."]
    return [] if cells else ["Only how the file is written changed: that goes with the whole file."]


def _as_text(old: list[dict], new: list[dict], change: Change) -> list[str]:
    was, now = _cell(old, change.old), _cell(new, change.new)
    before, after = _lines(was), _lines(now)
    if was is None or now is None:
        body = [*(f"-{line}" for line in before), *(f"+{line}" for line in after)]
    elif before == after:
        body = [*(f" {line}" for line in after[:_FEW]), *([" \u2026"] if len(after) > _FEW else [])]
    else:
        body = ["  \u2026" if line.startswith("@@") else line for line in list(unified_diff(before, after, lineterm="", n=_FEW))[3:]]
    title = f"Cell {change.new + 1}" if change.new is not None else f"Old cell {change.old + 1}"
    kind = _KINDS.get((now or was)["cell_type"], " (other)")
    return [f"@@ {', '.join([f'{title}{kind}', *_notes(was, now, change)])} @@", *body]


def _notes(was: dict | None, now: dict | None, change: Change) -> Iterator[str]:
    if was is None or now is None:
        yield "new" if was is None else "deleted"
        return
    if change.moved:
        yield f"moved from {change.old + 1}"
    if any(was.get(key) != now.get(key) for key in ("outputs", "execution_count")):
        yield "its results changed"
    if any(was.get(key) != now.get(key) for key in (was.keys() | now.keys()) - {"id", "source", "outputs", "execution_count"}):
        yield "its tags or settings changed"


def _cell(cells: list[dict], at: int | None) -> dict | None:
    return cells[at] if at is not None else None


def _lines(cell: dict | None) -> list[str]:
    source = nb.source_of(cell) if cell is not None else ""
    return source.removesuffix("\n").split("\n") if source else []


# The file with one change


def _changed(into: str, out: str, links: tuple[Pair, ...], change: Change) -> str:
    """`into` with the change alone, from `out`. `links`: which cell of the first is which of the second."""
    if change.new is None:
        return _without(into, change.old)
    words = _words(into, out, change)
    if change.old is not None and not change.moved:
        return _instead(into, change.old, words)
    after = max((pair.old for pair in links if not pair.moved and pair.new < change.new), default=-1)
    if change.old is None:
        return _with(into, after + 1, words)
    return _with(_without(into, change.old), after + 1 - (change.old < after), words)


def _words(into: str, out: str, change: Change) -> str:
    """The cell as `into` would have it: as it is in `out` when both are written the same way."""
    book, other = nb.read(into.encode()), nb.read(out.encode())
    style = _style(book, into, other)
    cell = other.cells[change.new]
    fit = _fit(cell, book, _cell(book.cells, change.old))
    if fit is cell and style._replace(end="") == other.style._replace(end=""):
        begin, end = cell_spans(out)[1][change.new]
        return out[begin:end]
    return nb.written_cell(fit, style)


def _style(book: nb.Notebook, text: str, other: nb.Notebook) -> nb.Style:
    """With letters outside ASCII written as in the other when this one has none."""
    return book.style._replace(escaped=other.style.escaped) if text.isascii() and not book.style.escaped else book.style


def _fit(cell: dict, book: nb.Notebook, replaced: dict | None) -> dict:
    """With a name of its own where cells have one, without any in an older notebook."""
    minor = book.data.get("nbformat_minor")
    if not isinstance(minor, int) or minor < _FIRST_WITH_NAMES:
        return {key: value for key, value in cell.items() if key != "id"} if "id" in cell else cell
    others = {name(each) for each in book.cells if each is not replaced}
    if name(cell) is not None and name(cell) not in others:
        return cell
    own = name(replaced) if replaced is not None else None
    return dict(sorted({**cell, "id": own or uuid.uuid4().hex[:8]}.items()))


def _instead(text: str, at: int, words: str) -> str:
    begin, end = cell_spans(text)[1][at]
    return text[:begin] + words + text[end:]


def _without(text: str, at: int) -> str:
    (first, last), spans = cell_spans(text)
    if len(spans) == 1:
        begin, end = first, last
    elif at + 1 < len(spans):
        begin, end = spans[at][0], spans[at + 1][0]
    else:
        begin, end = spans[at - 1][1], spans[at][1]
    return text[:begin] + text[end:]


def _with(text: str, at: int, words: str) -> str:
    (first, last), spans = cell_spans(text)
    style = nb.read(text.encode()).style
    if not spans:
        ahead, behind = (f"{style.newline}{style.indent * depth}" if style.indent is not None else "" for depth in (2, 1))
        return text[:first] + ahead + words + behind + text[last:]
    comma = text[spans[0][1] : spans[1][0]] if len(spans) > 1 else _comma(style)
    if at < len(spans):
        return text[: spans[at][0]] + words + comma + text[spans[at][0] :]
    return text[: spans[-1][1]] + comma + words + text[spans[-1][1] :]


def _comma(style: nb.Style) -> str:
    if style.indent is not None:
        return f",{style.newline}{style.indent * 2}"
    return "," if style.tight else ", "
