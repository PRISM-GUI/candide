"""The commas and colons that clang-tidy's removals leave alone: it exports `static_assert(x, )` and counts on this step, which its
own --fix does (clang::format::cleanupAroundReplacements)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

_FAR = 2000  # blanks between what was removed and what stands beside it


class Removed(NamedTuple):
    at: int  # the place in the text without it
    initializer: bool  # it was one of a constructor, as `a(1)` or `a{1}`


def without_orphans(text: str, removed: Iterable[Removed]) -> str:
    """`text`, from which something was removed at these places, without the comma or colon that then has no use."""
    places = sorted(removed)
    while places:
        place = places.pop()
        if (orphan := _orphan(text, place)) is None:
            continue
        start, end = orphan
        text = text[:start] + text[end:]
        for index in range(len(places) - 1, -1, -1):
            if places[index].at <= start:
                break
            places[index] = places[index]._replace(at=max(start, places[index].at - (end - start)))
    return text


def _orphan(text: str, place: Removed) -> tuple[int, int] | None:
    before = len(text[max(0, place.at - _FAR) : place.at].rstrip()) + max(0, place.at - _FAR) - 1
    after = min(place.at + _FAR, len(text)) - len(text[place.at : place.at + _FAR].lstrip())
    if before < 0 or after >= len(text):
        return None
    left, right = text[before], text[after]
    opens = left == ":" and place.initializer and text[before - 1 : before] != ":"
    if right == "," and (left in "(," or opens):
        return after, _after_spaces(text, after + 1)
    if left == "," and right == ")":
        return before, _after_spaces(text, before + 1)
    if (left == "," or opens) and right == "{" and place.initializer:
        stuck = not text[before - 1 : before].isspace() and text[before + 1].isspace()  # one space stays before the brace
        return before, max(before + 1, _after_spaces(text, before + 1) - stuck)
    return None


def _after_spaces(text: str, at: int) -> int:
    while text[at : at + 1] in (" ", "\t"):
        at += 1
    return at
