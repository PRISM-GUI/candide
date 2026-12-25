"""The problems of a file, each once: a build and a language server that ask the same compiler say the same."""

from __future__ import annotations

import re
from collections.abc import Iterable

from candide.core.facts import Fact

_CODE = re.compile(r" \[[^\[\]]+\]$")  # the warning's name, which a compiler adds and a server does not


def told_once(facts: Iterable[Fact]) -> list[Fact]:
    return list({_what(fact): fact for fact in reversed(list(facts))}.values())[::-1]


def _what(fact: Fact) -> tuple:
    said = (fact.message or "").partition("\n")[0]
    return fact.location.path, (fact.data or {}).get("cell"), fact.location.range.start, _CODE.sub("", said)
