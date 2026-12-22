"""Which lines the tests ran, from the JSON reports of coverage.py and gcovr: facts, and what an editor shows."""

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

KIND = "coverage"
Lines = dict[str, tuple[list[int], list[int]]]  # by file: the lines run and missed, from 1
_AT = Range(Position(0, 0), Position(0, 0))


def digest(text: str) -> str:
    """Of the text the lines were counted in: another text has other lines."""
    return hashlib.sha256("\n".join(text.splitlines()).encode("utf-8", "replace")).hexdigest()


def from_coverage_py(report: str) -> Lines:
    try:
        files = json.loads(report)["files"]
        return {name: (file["executed_lines"], file["missing_lines"]) for name, file in files.items()}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def from_gcovr(report: str) -> Lines:
    """A line can be there several times, once a template's instance: run when one of them ran."""
    try:
        return {file["file"]: _run_or_not(file["lines"]) for file in json.loads(report)["files"]}
    except (ValueError, KeyError, TypeError):
        return {}


def _run_or_not(lines: list[dict]) -> tuple[list[int], list[int]]:
    counted = [line for line in lines if not line.get("gcovr/noncode") and not line.get("gcovr/excluded")]
    covered = {line["line_number"] for line in counted if line["count"] > 0}
    return sorted(covered), sorted({line["line_number"] for line in counted} - covered)


def texts_unchanged_since(root: pathlib.Path, started: float) -> Callable[[str], str | None]:
    """A file's text, None when it changed after `started`: its lines are then another text's."""

    def text_of(path: str) -> str | None:
        file = root / path
        try:
            return None if file.stat().st_mtime > started else file.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return None

    return text_of


def coverage_facts(
    lines: Lines, root: pathlib.Path, text_of: Callable[[str], str | None], source: str
) -> list[Fact]:
    """One fact a file of the project: value, the percentage run; data, its lines from 0.
    `text_of(path)`: the text that ran, None when it is not known any more."""
    facts = []
    for name, (covered, missed) in lines.items():
        path = shown(pathlib.PurePath(root / name), root)
        text = text_of(path) if names_a_project_file(path) else None
        if text is None or not covered and not missed:
            continue
        data = {"covered": [line - 1 for line in covered], "missed": [line - 1 for line in missed], "of": digest(text)}
        percent = 100 * len(covered) / (len(covered) + len(missed))
        facts.append(Fact(KIND, Location(path, _AT), source, None, value=percent, data=data))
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
