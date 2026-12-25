"""Which lines the tests ran, as coverage.py, gcov, go, or what writes lcov counted them: facts, and what an editor shows."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import NamedTuple

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.workspace import names_a_project_file
from candide.plugins.compiler_output import shown

KIND = "coverage"
Lines = dict[str, tuple[list[int], list[int]]]  # by file: the lines run and missed, from 1
_AT = Range(Position(0, 0), Position(0, 0))
_LCOV_LINE = re.compile(r"([1-9]\d{0,8}),(-?\d+)")
_GO_BLOCK = re.compile(r"^(?P<file>.+):(?P<line>\d+)\.(?P<column>\d+),(?P<last>\d+)\.(?P<end>\d+) \d+ (?P<times>\d+)$")
_NOT_CODE = re.compile(r"\s*(//|/\*|\*|\W*$)")  # a comment, or braces alone


class Counted(NamedTuple):
    """What one run of the tests told of the lines."""

    facts: list[Fact] = []
    said: str = ""  # "67 % of the lines run", or why it is not known


def digest(text: str) -> str:
    """Of the text the lines were counted in: another text has other lines."""
    return hashlib.sha256("\n".join(text.splitlines()).encode("utf-8", "replace")).hexdigest()


def from_coverage_py(report: str) -> Lines:
    try:
        files = json.loads(report)["files"]
        return {name: (file["executed_lines"], file["missing_lines"]) for name, file in files.items()}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


def _by_count(times: Mapping[str, Mapping[int, int]]) -> Lines:
    return {
        name: (sorted(line for line, count in lines.items() if count > 0), sorted(line for line, count in lines.items() if count <= 0))
        for name, lines in times.items()
    }


def from_lcov(report: str) -> Lines:
    """vitest, jest, node and cargo-llvm-cov write it."""
    found: dict[str, dict[int, int]] = {}
    of: dict[int, int] = {}
    for line in report.splitlines():
        kind, _, said = line.partition(":")
        if kind == "SF":
            of = found.setdefault(said, {})
        elif kind == "DA" and (match := _LCOV_LINE.match(said)):
            of[int(match[1])] = max(of.get(int(match[1]), 0), int(match[2]))
    return _by_count(found)


def together(told: Iterable[Lines]) -> Lines:
    """What several runs told: a line that one of them ran is run."""
    found: dict[str, dict[int, int]] = {}
    for lines in told:
        for name, (covered, missed) in lines.items():
            of = found.setdefault(name, {})
            for line, times in (*((line, 0) for line in missed), *((line, 1) for line in covered)):
                of[line] = max(of.get(line, 0), times)
    return _by_count(found)


def from_go(report: str, text_of: Callable[[str], str | None]) -> Lines:
    """go counts blocks, from a column of a line to one of another: a line runs when a block with code on it does. `text_of`
    takes a file as go names it, by its package."""
    found: dict[str, dict[int, int]] = {}
    texts: dict[str, list[bytes]] = {}
    for match in filter(None, map(_GO_BLOCK.match, report.splitlines())):
        name, first, last = match["file"], int(match["line"]), int(match["last"])
        if name not in texts:
            texts[name] = [line.encode() for line in (text_of(name) or "").split("\n")]
        lines, of = texts[name], found.setdefault(name, {})
        for number in range(max(first, 1), min(last, len(lines)) + 1):
            of_block = lines[number - 1][int(match["column"]) - 1 if number == first else 0 : int(match["end"]) - 1 if number == last else None]
            if is_code(of_block.decode(errors="replace")):
                of[number] = max(of.get(number, 0), int(match["times"]))
    return _by_count(found)


def is_code(text: str) -> bool:
    # simplify: a line in the middle of a comment that begins as code does counts as code; a parser would tell.
    return not _NOT_CODE.match(text)


def only_code(lines: Lines, text_of: Callable[[str], str | None]) -> Lines:
    """For one that counts every line of a file, node: without the blank ones."""

    def kept(name: str, numbers: list[int]) -> list[int]:
        text = (text_of(name) or "").split("\n")
        return [number for number in numbers if number <= len(text) and is_code(text[number - 1])]

    return {name: (kept(name, covered), kept(name, missed)) for name, (covered, missed) in lines.items()}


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


def counted(facts: list[Fact], problem: str = "no coverage: no line of the project was counted") -> Counted:
    percent = total(facts)
    return Counted(facts, problem if percent is None else f"{percent:.0f} % of the lines run")


def counts(facts: list[Fact]) -> tuple[int, int] | None:
    """How many lines of one file the tests ran and missed; None when no run told."""
    data = facts[0].data if facts else None
    covered, missed = (data.get("covered"), data.get("missed")) if isinstance(data, dict) else (None, None)
    return (len(covered), len(missed)) if _are_lines(covered) and _are_lines(missed) else None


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
