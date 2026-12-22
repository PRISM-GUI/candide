"""Which lines the tests ran, from coverage.py's JSON report: facts, and what an editor shows."""

from __future__ import annotations

import hashlib
import json
import pathlib
from collections.abc import Callable, Iterable
from dataclasses import replace

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.workspace import names_a_project_file
from candide.plugins.compiler_output import shown

SOURCE = "pytest.coverage"
KIND = "coverage"
_AT = Range(Position(0, 0), Position(0, 0))


def digest(text: str) -> str:
    """Of the text the lines were counted in: another text has other lines."""
    return hashlib.sha256("\n".join(text.splitlines()).encode("utf-8", "replace")).hexdigest()


def coverage_facts(report: str, root: pathlib.Path, text_of: Callable[[str], str | None]) -> list[Fact]:
    """One fact a file of the project: value, the percentage run; data, its lines from 0.
    `text_of(path)`: the text that ran, None when it is not known any more."""
    try:
        files = json.loads(report)["files"]
    except (ValueError, KeyError, TypeError):
        return []
    facts = []
    for name, file in files.items():
        path = shown(pathlib.PurePath(root / name), root)
        text = text_of(path) if names_a_project_file(path) else None
        covered, missed = file["executed_lines"], file["missing_lines"]
        if text is None or not covered and not missed:
            continue
        data = {"covered": [line - 1 for line in covered], "missed": [line - 1 for line in missed], "of": digest(text)}
        percent = 100 * len(covered) / (len(covered) + len(missed))
        facts.append(Fact(KIND, Location(path, _AT), SOURCE, None, value=percent, data=data))
    return facts


def for_history(fact: Fact) -> Fact:
    """Kept for each run: how many lines, not which."""
    return replace(fact, data={name: len(fact.data[name]) for name in ("covered", "missed")})


def total(facts: Iterable[Fact]) -> float | None:
    """The percentage of all the lines."""
    counts = [(len(fact.data["covered"]), len(fact.data["missed"])) for fact in facts]
    lines = sum(map(sum, counts))
    return 100 * sum(covered for covered, _missed in counts) / lines if lines else None


def lines_in(facts: list[Fact], text: str) -> tuple[list[int], list[int]] | None:
    """(covered, missed) for an editor showing `text`; None when they are another text's."""
    if not facts:
        return [], []
    data = facts[0].data or {}
    covered, missed = data.get("covered"), data.get("missed")
    if data.get("of") != digest(text) or not _are_lines(covered) or not _are_lines(missed):
        return None
    return covered, missed


def _are_lines(value: object) -> bool:
    """The facts are in the project's folder: a cloned one could ship any."""
    return isinstance(value, list) and all(type(line) is int and line >= 0 for line in value)
