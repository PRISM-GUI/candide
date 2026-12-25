"""Two versions of a notebook that come from a third, brought together cell by cell: git compares the lines of its JSON,
where a cell that was only run again is a conflict. Pure."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

from candide.core import notebook as nb

_ALIKE = 0.5  # what two sources share, from 0 to 1, to be one cell that changed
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


@dataclass(frozen=True)
class Merged:
    book: nb.Notebook
    conflicts: int  # cells with markers in their source
    kept: tuple[Kept, ...] = ()


def merged(base: nb.Notebook | None, first: nb.Notebook, second: nb.Notebook, text_merge: TextMerge) -> Merged:
    """`base` None: each side made the file."""
    before = base.cells if base is not None else []
    firsts, seconds = _placed(before, first.cells), _placed(before, second.cells)
    cells, conflicts, kept = [], 0, []
    for at in range(len(before) + 1):
        cells += _added(firsts.added[at], seconds.added[at])
        if at < len(before):
            cell, clash = _one(before[at], firsts.kept[at], seconds.kept[at], text_merge)
            cells += [cell] if cell is not None else []
            conflicts += clash
            kept += _kept_of_cell(before[at], firsts.kept[at], seconds.kept[at])
    data = _merged_keys(base.data if base is not None else {}, first.data, second.data)
    minor = max(book.data.get("nbformat_minor") or 0 for book in (first, second))
    data |= {"nbformat_minor": minor, "cells": _named(cells) if minor >= _FIRST_WITH_NAMES else cells}
    beside = [_dict(book.data.get("metadata")) if book is not None else {} for book in (base, first, second)]
    data["metadata"] = _merged_keys(*beside)
    return Merged(nb.Notebook(data, first.style), conflicts, (*_kept(*beside), *kept))


# Which cell is which


@dataclass(frozen=True)
class _Side:
    kept: list[dict | None]  # what each cell of the base became
    added: list[list[dict]]  # those before each cell of the base, then those after the last


def _placed(base: list[dict], side: list[dict]) -> _Side:
    pairs = _pairs(base, side)
    kept: list[dict | None] = [None] * len(base)
    added: list[list[dict]] = [[] for _ in range(len(base) + 1)]
    after = 0
    base_of = {of: at for at, of in pairs}
    for number, cell in enumerate(side):
        if (at := base_of.get(number)) is None:
            added[after].append(cell)
        else:
            kept[at], after = cell, at + 1
    return _Side(kept, added)


def _pairs(base: list[dict], side: list[dict]) -> list[tuple[int, int]]:
    """In order in both: a cell that was moved is one deleted and one added."""
    labels = {}
    for at, cell in enumerate(base):
        labels.setdefault(_name(cell) or _words(cell), at)
        labels.setdefault(_words(cell), at)
    told = [labels.get(_name(cell), labels.get(_words(cell), -1)) for cell in side]
    own = [labels[_words(cell)] if _name(cell) is None else at for at, cell in enumerate(base)]
    pairs = []
    for kind, a, b, c, d in SequenceMatcher(None, own, told, autojunk=False).get_opcodes():
        if kind == "equal":
            pairs += zip(range(a, b), range(c, d))
        elif kind == "replace":
            pairs += _alike(base, side, range(a, b), range(c, d))
    return pairs


def _alike(base: list[dict], side: list[dict], olds: range, news: range) -> list[tuple[int, int]]:
    pairs, start = [], news.start
    for old in olds:
        found = next((new for new in range(start, news.stop) if _is_changed(base[old], side[new])), None)
        if found is not None:
            pairs.append((old, found))
            start = found + 1
    return pairs


def _is_changed(old: dict, new: dict) -> bool:
    """simplify: any two sources that share half of their letters, the first found; nbdime weighs all the pairs."""
    if old["cell_type"] != new["cell_type"] or (_name(old) and _name(new) and _name(old) != _name(new)):
        return False
    matcher = SequenceMatcher(None, nb.source_of(old), nb.source_of(new), autojunk=False)
    return matcher.quick_ratio() >= _ALIKE and matcher.ratio() >= _ALIKE


def _name(cell: dict) -> str | None:
    return cell["id"] if isinstance(cell.get("id"), str) else None


def _words(cell: dict) -> tuple[str, str]:
    return cell["cell_type"], nb.source_of(cell)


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


def _kept_of_cell(base: dict, first: dict | None, second: dict | None) -> list[Kept]:
    """None for one without a name: older notebooks give none to say which it is."""
    if first is None or second is None or _name(first) is None:
        return []
    return _kept(*(_dict(cell.get("metadata")) for cell in (base, first, second)), first["id"])


def _kept(base: dict, first: dict, second: dict, cell: str = "") -> list[Kept]:
    keys = [key for key in dict.fromkeys([*first, *second, *base]) if key not in _UNSAID]
    changed = [key for key in keys if base.get(key) not in (first.get(key), second.get(key))]
    said = [(key, _in_words(first.get(key)), _in_words(second.get(key))) for key in changed]
    return [Kept("kernel" if key == "kernelspec" else str(key), ours, theirs, cell) for key, ours, theirs in said if ours != theirs]


def _in_words(value: object) -> str:
    if isinstance(value, dict) and isinstance(value.get("name"), str):  # a kernel
        value = value["name"]
    if isinstance(value, list) and all(isinstance(each, str) for each in value):  # tags
        value = ", ".join(value)
    text = " ".join((value if isinstance(value, str) else json.dumps(value)).split()) if value not in (None, "") else "none"
    return text if len(text) <= _MOST_WORDS else f"{text[:_MOST_WORDS]}\u2026"


def _named(cells: list[dict]) -> list[dict]:
    """Each with a name of its own."""
    seen, named = set(), []
    for cell in cells:
        if _name(cell) is None or cell["id"] in seen:
            cell = {**cell, "id": uuid.uuid4().hex[:8]}
        seen.add(cell["id"])
        named.append(cell)
    return named
