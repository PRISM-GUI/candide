"""The problems of a file, each once: a build and a language server that ask the same compiler say the same, and a mistake in a template is said
for each of the types it is used with."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import replace

from candide.core.facts import Fact

_CODE = re.compile(r" \[[^\[\]]+\]$")  # the warning's name, which a compiler adds and a server does not
_DIRECTIVE = re.compile(r"^#(?:warning|error) ")  # a compiler says it, and clangd only what follows
# The shapes a compiler gives quotes, where a server writes plain ones: the same mistake said twice.
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_TYPES = re.compile(r"(?<=['\u2018])([^'\u2018\u2019<\[]+)[<\[][^'\u2018\u2019]*(?=['\u2019])")  # of 'mask<int, 3>', what follows the name
_MOST_NOTES = 200  # below one problem


def once_by[T](items: Iterable[T], key: Callable[[T], object]) -> list[T]:
    """The first of each `key`, in the order they come."""
    return list({key(item): item for item in reversed(list(items))}.values())[::-1]


def told_once(facts: Iterable[Fact]) -> list[Fact]:
    alike: dict[tuple, list[Fact]] = {}
    for fact in once_by(facts, lambda fact: (*_what(fact, _said(fact)), _severity(fact))):
        alike.setdefault((*_what(fact, _TYPES.sub(r"\1", _said(fact))), _severity(fact)), []).append(fact)
    return [_together(each) for each in alike.values()]


def _severity(fact: Fact) -> str:
    return (fact.data or {}).get("severity")


def times(fact: Fact) -> int:
    """How many this one stands for."""
    return (fact.data or {}).get("times", 1)


def _together(facts: list[Fact]) -> Fact:
    """The first, with the notes of all: where each of the types comes from."""
    if len(facts) == 1:
        return facts[0]
    notes = dict.fromkeys(note for fact in facts for note in (fact.data or {}).get("notes") or ())
    return replace(facts[0], data={**(facts[0].data or {}), "notes": list(notes)[:_MOST_NOTES], "times": len(facts)})


def _said(fact: Fact) -> str:
    return _DIRECTIVE.sub("", _CODE.sub("", (fact.message or "").partition("\n")[0])).translate(_QUOTES)


def _what(fact: Fact, said: str) -> tuple:
    return fact.location.path, (fact.data or {}).get("cell"), fact.location.range.start, said
