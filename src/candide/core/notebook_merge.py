"""Two versions of a notebook that come from a third, brought together cell by cell: git compares the lines of its JSON,
where a cell that was only run again is a conflict. Pure."""

from __future__ import annotations

import copy
import itertools
import json
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from candide.core import notebook as nb
from candide.core.notebook_pairs import name as _name
from candide.core.notebook_pairs import pairs
from candide.core.notebook_pairs import words as _words

_FIRST_WITH_NAMES = 5  # nbformat 4.5: each cell has an "id"

# (what both had, the first side, the second) -> the text of both, with git's markers where they meet; whether there are.
TextMerge = Callable[[str, str, str], tuple[str, bool]]


# Beside the cells, what Jupyter writes by itself: of no interest to whoever merges.
_UNSAID = {"language_info", "execution", "ExecuteTime", "collapsed", "scrolled", "jp-MarkdownHeadingCollapsed"}
_MOST_WORDS = 60


@dataclass(frozen=True)
class Kept:
    """What both sides changed beside the text: the first side's stayed."""

    what: str  # "kernel", "tags", or the notebook's own word
    first: str
    second: str
    cell: str = ""  # its name; "": it is about the notebook
    key: str = field(default="", compare=False)  # in the metadata
    values: tuple[dict, dict] = field(default=({}, {}), compare=False)  # what each side has there, with what goes with it


@dataclass(frozen=True)
class Merged:
    book: nb.Notebook
    conflicts: int  # cells with markers in their source
    kept: tuple[Kept, ...] = ()
    moved: int = 0  # cells that a side moved, and are where it put them


def merged(base: nb.Notebook | None, first: nb.Notebook, second: nb.Notebook, text_merge: TextMerge) -> Merged:
    """`base` None: each side made the file."""
    before = base.cells if base is not None else []
    firsts, seconds = _placed(before, first.cells), _placed(before, second.cells)
    cells, conflicts, merged_at = [], 0, {}
    ones = [_one(*versions, text_merge) for versions in zip(before, firsts.kept, seconds.kept)]
    moved = {at for at in firsts.moved | seconds.moved if ones[at][0] is not None}
    for at in range(len(before) + 1):
        cells += _added(_there(firsts.added[at], ones), _there(seconds.added[at], ones, but=firsts.moved))
        if at < len(before):
            cell, clash = ones[at]
            conflicts += clash
            if cell is not None and at not in moved:
                merged_at[at] = len(cells)
                cells.append(cell)
    data = _merged_keys(base.data if base is not None else {}, first.data, second.data)
    minor = max(book.data.get("nbformat_minor") or 0 for book in (first, second))
    named = _named(cells) if minor >= _FIRST_WITH_NAMES else cells
    data |= {"nbformat_minor": minor, "cells": named}
    kept = [
        each
        for at, placed in merged_at.items()
        for each in _kept_of_cell(before[at], firsts.kept[at], seconds.kept[at], named[placed])
    ]
    beside = [_dict(book.data.get("metadata")) if book is not None else {} for book in (base, first, second)]
    data["metadata"] = _merged_keys(*beside)
    book, of_book = nb.Notebook(data, first.style), _kept(*beside)
    for each in of_book:
        take_side(book, each, 0)  # with its language, which may be as it was on this side
    return Merged(book, conflicts, (*of_book, *kept), moved=len(moved))


# Which cell is which


@dataclass(frozen=True)
class _Side:
    kept: list[dict | None]  # what each cell of the base became
    added: list[list[dict | int]]  # those before each cell of the base, then those after the last; a number: the base's, moved there
    moved: frozenset[int]


def _placed(base: list[dict], side: list[dict]) -> _Side:
    kept: list[dict | None] = [None] * len(base)
    added: list[list[dict | int]] = [[] for _ in range(len(base) + 1)]
    after = 0
    found = {pair.new: pair for pair in pairs(base, side)}
    for number, cell in enumerate(side):
        pair = found.get(number)
        if pair is None:
            added[after].append(cell)
        elif pair.moved:
            added[after].append(pair.old)
            kept[pair.old] = cell
        else:
            kept[pair.old], after = cell, pair.old + 1
    return _Side(kept, added, frozenset(pair.old for pair in found.values() if pair.moved))


def _there(added: list[dict | int], ones: list[tuple[dict | None, bool]], but: frozenset[int] = frozenset()) -> list[dict]:
    """The cells themselves, without those the other side moved elsewhere (`but`)."""
    cells = [each if isinstance(each, dict) else ones[each][0] for each in added if isinstance(each, dict) or each not in but]
    return [cell for cell in cells if cell is not None]


# What becomes of each


def _added(first: list[dict], second: list[dict]) -> Iterable[dict]:
    """Those of both, one that is the same in both once."""
    there = [_words(cell) for cell in second]
    cells, at = [], 0
    for cell in first:
        if _words(cell) in there[at:]:
            same = there.index(_words(cell), at)
            cells += second[at:same]
            at = same + 1
        cells.append(cell)
    return [*cells, *second[at:]]


def _one(base: dict, first: dict | None, second: dict | None, text_merge: TextMerge) -> tuple[dict | None, bool]:
    if first is None or second is None:
        left = first or second
        if left is None or _words(left) == _words(base):
            return None, False
        text, _ = text_merge(*(_ended(nb.source_of(cell)) if cell is not None else "" for cell in (base, first, second)))
        return _with_source(left, text), True
    beside = {key: _merged_keys(*(_dict(cell.get(key)) for cell in (base, first, second))) for key in ("metadata", "attachments")}
    beside = {key: value for key, value in beside.items() if value or key in first or key in second}
    if _words(second) == _words(base) or _words(first) == _words(second):
        ran_there_only = _words(first) == _words(second) and first.get("outputs") == base.get("outputs")
        return {**(second if ran_there_only else first), **beside}, False
    if _words(first) == _words(base):
        return {**second, **beside}, False
    text, clash = text_merge(*(_ended(nb.source_of(cell)) for cell in (base, first, second)))
    return _with_source({**first, **beside}, text), clash


def _ended(text: str) -> str:
    return text if text.endswith("\n") else f"{text}\n"


def _with_source(cell: dict, text: str) -> dict:
    """Its results are not those of this text."""
    ran = {"execution_count": None, "outputs": []} if cell["cell_type"] == "code" else {}
    return {**cell, **ran, "source": nb.lines_of(text.removesuffix("\n"))}


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _merged_keys(base: dict, first: dict, second: dict) -> dict:
    """Each key as the side that changed it has it; the first when both did."""
    missing = object()
    chosen = {}
    for key in [*first, *(key for key in second if key not in first)]:
        ours, theirs, was = first.get(key, missing), second.get(key, missing), base.get(key, missing)
        value = theirs if ours == was else ours
        if value is not missing:
            chosen[key] = value
    return chosen


def side_taken(book: nb.Notebook, kept: Kept) -> int | None:
    """0 or 1, the first side's or the second's; None for something else, or a cell that is gone."""
    missing = object()
    beside = _metadata(book, kept.cell)
    here = beside.get(kept.key, missing) if beside is not None else None
    return next((side for side, values in enumerate(kept.values) if beside is not None and here == values.get(kept.key, missing)), None)


def take_side(book: nb.Notebook, kept: Kept, side: int) -> None:
    if (beside := _metadata(book, kept.cell)) is None:
        return
    for key in {*kept.values[0], *kept.values[1]}:
        beside.pop(key, None)
    beside.update(copy.deepcopy(kept.values[side]))


def _metadata(book: nb.Notebook, cell: str) -> dict | None:
    holder = book.data if not cell else next((each for each in book.cells if _name(each) == cell), None)
    if holder is None:
        return None
    if not isinstance(holder.get("metadata"), dict):
        holder["metadata"] = {}
    return holder["metadata"]


def _kept_of_cell(base: dict, first: dict | None, second: dict | None, cell: dict) -> list[Kept]:
    """None for a cell that one side did not have. `cell`: it in the notebook as it is, which says its name, the one
    `_named` gave a cell of a notebook older than names."""
    if first is None or second is None or _name(cell) is None:
        return []
    return _kept(*(_dict(each.get("metadata")) for each in (base, first, second)), _name(cell))


def _kept(base: dict, first: dict, second: dict, cell: str = "") -> list[Kept]:
    keys = [key for key in dict.fromkeys([*first, *second, *base]) if key not in _UNSAID]
    changed = [key for key in keys if base.get(key) not in (first.get(key), second.get(key))]
    said = [(key, _in_words(first.get(key)), _in_words(second.get(key))) for key in changed]
    return [
        Kept("kernel" if key == "kernelspec" else str(key), ours, theirs, cell, key, (_with_its(first, key), _with_its(second, key)))
        for key, ours, theirs in said
        if ours != theirs
    ]


def _with_its(metadata: dict, key: str) -> dict:
    """A kernel's language goes with it."""
    return {each: metadata[each] for each in ((key, "language_info") if key == "kernelspec" else (key,)) if each in metadata}


def _in_words(value: object) -> str:
    if isinstance(value, dict) and isinstance(value.get("name"), str):  # a kernel
        value = value["name"]
    if isinstance(value, list) and all(isinstance(each, str) for each in value):  # tags
        value = ", ".join(value)
    text = " ".join((value if isinstance(value, str) else json.dumps(value)).split()) if value not in (None, "") else "none"
    return text if len(text) <= _MOST_WORDS else f"{text[:_MOST_WORDS]}\u2026"


def _names_of_place(at: int) -> Iterator[str]:
    return (uuid.uuid5(uuid.NAMESPACE_OID, f"candide cell {at} {again}").hex[:8] for again in itertools.count())


def _named(cells: list[dict]) -> list[dict]:
    """Each with a name of its own: a cell that has none, or has another's, is named after its place, which a merge of
    these same versions gives it again, so that what both sides changed beside it is found beside it."""
    seen, named, taken = set(), [], {_name(cell) for cell in cells}
    for at, cell in enumerate(cells):
        if _name(cell) is None or cell["id"] in seen:
            cell = {**cell, "id": next(name for name in _names_of_place(at) if name not in taken)}
        seen.add(cell["id"])
        named.append(cell)
    return named
