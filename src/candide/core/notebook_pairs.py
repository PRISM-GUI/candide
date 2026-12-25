"""Which cell of a notebook is which in another version of it, one that was moved too. Pure."""

from __future__ import annotations

import bisect
from collections.abc import Iterable
from difflib import SequenceMatcher
from typing import NamedTuple

from candide.core import notebook as nb

_ALIKE = 0.5  # what two sources share, from 0 to 1, to be one cell that changed


class Pair(NamedTuple):
    old: int
    new: int
    moved: bool = False  # it is not where it was, among those that stayed


def name(cell: dict) -> str | None:
    return cell["id"] if isinstance(cell.get("id"), str) else None


def words(cell: dict) -> tuple[str, str]:
    return cell["cell_type"], nb.source_of(cell)


def said_of_move(before: list[dict], after: list[dict], pair: Pair) -> tuple[str, str]:
    """After the name of the cell as it was, and after that of what it is now."""
    changed = " and changed" if words(before[pair.old]) != words(after[pair.new]) else ""
    return f", moved to cell {pair.new + 1}{changed}", f", moved from cell {pair.old + 1}{changed}"


def pairs(before: list[dict], after: list[dict]) -> list[Pair]:
    """Those of both, in the order of `after`. One is told by its name (its "id"), else by its text."""
    same, replaced = _in_order(before, after)
    olds, news = {pair.old for pair in same}, {pair.new for pair in same}
    elsewhere = moved(before, after, [at for at in range(len(before)) if at not in olds], [at for at in range(len(after)) if at not in news])
    olds |= {pair.old for pair in elsewhere}
    news |= {pair.new for pair in elsewhere}
    changed = [
        pair
        for some, others in replaced
        for pair in _alike(before, after, [at for at in some if at not in olds], [at for at in others if at not in news])
    ]
    found = sorted([*same, *elsewhere, *changed], key=lambda pair: pair.new)
    stayed = _longest_rise([pair.old for pair in found])
    return [pair._replace(moved=pair.old not in stayed) for pair in found]


def _names(cells: Iterable[dict]) -> set[str]:
    return {name(cell) for cell in cells} - {None}


def _longest_rise(places: list[int]) -> set[int]:
    """The most of them, all different, that each come after a smaller one: as few cells as can be were moved."""
    ends: list[int] = []  # of the rises of 1, 2, 3... places, the smallest last one
    before: dict[int, int | None] = {}
    for place in places:
        at = bisect.bisect_left(ends, place)
        before[place] = ends[at - 1] if at else None
        ends[at : at + 1] = [place]
    rise, place = set(), ends[-1] if ends else None
    while place is not None:
        rise.add(place)
        place = before[place]
    return rise


def _in_order(before: list[dict], after: list[dict]) -> tuple[list[Pair], list[tuple[range, range]]]:
    """Those that stayed, and the cells that stand where others were."""
    labels, names = {}, _names(after)
    for at, cell in enumerate(before):
        labels.setdefault(name(cell) or words(cell), at)
        if name(cell) not in names:
            labels.setdefault(words(cell), at)
    told = [labels.get(name(cell), labels.get(words(cell), -1)) for cell in after]
    own = [labels[words(cell)] if name(cell) is None else at for at, cell in enumerate(before)]
    same, replaced = [], []
    for kind, a, b, c, d in SequenceMatcher(None, own, told, autojunk=False).get_opcodes():
        if kind == "equal":
            same += [Pair(old, new) for old, new in zip(range(a, b), range(c, d))]
        elif kind == "replace":
            replaced.append((range(a, b), range(c, d)))
    return same, replaced


def moved(before: list[dict], after: list[dict], olds: list[int], news: list[int]) -> list[Pair]:
    """Of the cells `olds` and `news` that did not stay in their order. One without a word is not known by its text."""
    named = {name(before[old]): old for old in olds if name(before[old]) is not None}
    written: dict[tuple[str, str], list[int]] = {}
    names = _names(after[new] for new in news)
    for old in reversed(olds):
        if words(before[old])[1].strip() and name(before[old]) not in names:
            written.setdefault(words(before[old]), []).append(old)
    found, taken = [], set()
    for new in news:
        by_words = written.get(words(after[new]), [])
        old = named.get(name(after[new]), next((at for at in reversed(by_words) if at not in taken), None))
        if old is not None and old not in taken:
            taken.add(old)
            found.append(Pair(old, new, moved=True))
    return found


def _alike(before: list[dict], after: list[dict], olds: Iterable[int], news: list[int]) -> list[Pair]:
    """In order in both."""
    found, start = [], 0
    for old in olds:
        at = next((at for at in range(start, len(news)) if _is_changed(before[old], after[news[at]])), None)
        if at is not None:
            found.append(Pair(old, news[at]))
            start = at + 1
    return found


def _is_changed(old: dict, new: dict) -> bool:
    """simplify: any two sources that share half of their letters, the first found; nbdime weighs all the pairs."""
    if old["cell_type"] != new["cell_type"] or (name(old) and name(new) and name(old) != name(new)):
        return False
    matcher = SequenceMatcher(None, nb.source_of(old), nb.source_of(new), autojunk=False)
    return matcher.quick_ratio() >= _ALIKE and matcher.ratio() >= _ALIKE
