"""Where a test failed and what of it, as its framework prints it: doctest, Catch2, GoogleTest, Boost.Test, Boost.UT, Qt Test, Unity,
Check, Criterion, GLib, assert(), the sanitizers of GCC and clang, go's race detector, Ginkgo, a panic of Rust, a trace of JavaScript,
an error of Fortran, a traceback of Python; and a VHDL or Verilog test bench, as GHDL and Icarus print it."""

from __future__ import annotations

import functools
import itertools
import os
import pathlib
import re
from collections.abc import Iterator
from urllib.request import url2pathname

from candide.core.ansi import strip_ansi
from candide.core.memory_reports import placed, reports
from candide.core.workspace import is_library, names_a_project_file
from candide.plugins import ginkgo, miri
from candide.plugins.build_model import TestResult
from candide.plugins.compiler_output import resolve, shown
from candide.plugins.go_races import races_of

_FILE = r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\s(][^:()\n]*)"
_PLACES = [
    re.compile(rf"^{_FILE}(?::|\()(?P<line>\d+)\)?: (?:(?:FATAL )?ERROR: |(?:fatal )?error: |Failure\b|FAILED:)"),
    re.compile(rf"^(?:[^:\s]+: )?{_FILE}:(?P<line>\d+): .*\b(?P<said>Assertion [`'].*' failed)"),  # glibc's assert
    re.compile(r"^(?P<said>Assertion failed: .*), file (?P<file>[^\n]+?), line (?P<line>\d+)"),  # a Mac's and Windows's
    re.compile(rf"^{_FILE}:(?P<line>\d+):\d+:(?:@\w+:\((?:assertion|report) (?:error|failure)\)|error):"),  # GHDL's
    re.compile(rf"^(?:ERROR|FATAL): {_FILE}:(?P<line>\d+): "),  # Icarus's
    re.compile(rf"^Loc: \[{_FILE}\((?P<line>\d+)\)\]"),  # Qt Test's
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?:\w+:FAIL\b|[FE]:|FAILED\b)"),  # Unity's, Check's, Boost.UT's
    re.compile(rf"^\[-+\] {_FILE}:(?P<line>\d+): Assertion"),  # Criterion's
    re.compile(rf"^(?:Bail out! )?(?:\S+:)?ERROR:{_FILE}:(?P<line>\d+):\w+: "),  # GLib's
    re.compile(rf"^{_FILE}:(?P<line>\d+):\d+: runtime error: "),  # UBSan's
    re.compile(rf"^At line (?P<line>\d+) of file {_FILE}"),  # Fortran's
    re.compile(r"^at (?:.+ \(|async )?(?P<url>file://)?(?P<file>(?:[A-Za-z]:|/)[^\n]*?):(?P<line>\d+):\d+\)?$"),  # JavaScript's, a call of its trace
    re.compile(rf"^thread '[^']*' (?:\(\d+\) )?panicked at (?:'(?P<said>.*)', )?{_FILE}:(?P<line>\d+):\d+"),  # Rust's
]
_LONGEST = 1000  # letters read of a line
_MOST_SAID, _MOST_LINES = 300, 8  # letters, and the lines they are looked for in
_MOST_FAILURES = 50  # of one test
_QT = re.compile(r"^(?:FAIL!|XPASS)\s*: (?P<said>.+)")  # the place comes after it, on a line of its own
_JAVASCRIPT = re.compile(r"^at .+:\d+:\d+\)?$")
_FRAME = re.compile(r'^File "(?P<file>[^"\n]+)", line (?P<line>\d+)')  # of a traceback, the last call last


def where_failed(result: TestResult, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    return result.failed_at or failing_place(result.output, folder, root)


def failing_place(output: str, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    """The first line of the project (from 0) that failed. `folder`: where the tests were built."""
    if broken := broken_memory(output, folder, root):
        return broken[0][0]
    if specs := _specs(output, folder, root):
        return specs[0][0]
    lines = [strip_ansi(line).strip()[:_LONGEST] for line in output.splitlines()]
    said = map(_place_in, lines)
    frames = (_FRAME.search(line) for line in reversed(lines))
    places = (_in_project(match, folder, root) for match in itertools.chain(said, frames) if match)
    return next(filter(None, places), None)


def broken_memory(output: str, folder: pathlib.Path, root: pathlib.Path) -> list[tuple[tuple[str, int], str, list[str]]]:
    """What the sanitizers, valgrind, Miri or go's race detector said of the program, with notes."""
    lines = [strip_ansi(line) for line in output.splitlines()]
    if _is_miri(output):
        return [(found.place, found.said, found.notes) for found in miri.errors_of(lines, functools.partial(own_place, folder=folder, root=root))]
    place_of = functools.cache(functools.partial(_own_place_or_named, folder=folder, root=root))
    if "Sanitizer" not in output and "runtime error: " not in output and "==" not in output:
        return []
    return placed(lines, place_of) + races_of(lines, place_of)


def _specs(output: str, folder: pathlib.Path, root: pathlib.Path) -> list[tuple[tuple[str, int], str]]:
    return ginkgo.failures(_lines(output), functools.partial(own_place, folder=folder, root=root)) if "] at: " in strip_ansi(output) else []


def _is_miri(output: str) -> bool:
    return f"error: {miri.BEHAVIOUR}" in output or f"error: {miri.LEAKED}" in output


def every_failure(result: TestResult, folder: pathlib.Path, root: pathlib.Path) -> list[tuple[tuple[str, int], str, list[str]]]:
    """Each line of the project where it failed, what of it, and the notes: a test may be a program with many inside."""
    if specs := _specs(result.output, folder, root):
        return [(place, said[:_MOST_SAID], []) for place, said in specs[:_MOST_FAILURES]]
    broken = broken_memory(result.output, folder, root)
    there = {place for place, _said, _notes in broken}
    return [*broken, *((place, said, []) for place, said in _every_failure(result, folder, root) if place not in there)]


def _every_failure(result: TestResult, folder: pathlib.Path, root: pathlib.Path) -> list[tuple[tuple[str, int], str]]:
    lines = _lines(result.output)
    placed = ((at, match) for at, line in enumerate(lines) if (match := _place_in(line.strip())) and not _JAVASCRIPT.search(line.strip()))
    found = {} if result.failed_at else {(place, _in_a_line(_said_at(lines, at, match))): None for at, match in placed if (place := _in_project(match, folder, root))}
    if found:
        return [(place, said or result.result.lower()) for place, said in itertools.islice(found, _MOST_FAILURES)]
    place = where_failed(result, folder, root)
    return [(place, result.message or what_failed(result.output) or result.result.lower())] if place else []


def what_failed(output: str) -> str:
    """The failure in a line; "" of what no framework listed here wrote."""
    lines = _lines(output)
    if specs := ginkgo.failures(lines, lambda file, line: (file, line)):
        return specs[0][1][:_MOST_SAID]
    if _is_miri(output) and (found := miri.errors_of(lines, lambda file, line: (file, line))):
        return found[0].said
    if "Sanitizer" in output and (broken := reports(lines)):
        return broken[0].said
    found = next(((at, match) for at, line in enumerate(lines) if (match := _place_in(line.strip()))), None)
    said = _of_traceback(lines) if found is None else _said_at(lines, *found)
    return _in_a_line(said)


def _lines(output: str) -> list[str]:
    return [strip_ansi(line).rstrip()[:_LONGEST] for line in output.splitlines()]


def _in_a_line(said: list[str]) -> str:
    return " ".join(" ".join(said).split())[:_MOST_SAID]


def _place_in(line: str) -> re.Match | None:
    return next(filter(None, (pattern.search(line) for pattern in _PLACES)), None)


def _said_at(lines: list[str], at: int, match: re.Match) -> list[str]:
    """Beside the place; else below it, up to a blank line; or above it, as Qt Test and JavaScript have it."""
    if said := match.groupdict().get("said"):
        return [said]
    before = lines[max(at - _MOST_LINES, 0) : at]
    if match.re.pattern.startswith("^Loc:"):
        started = next((n for n in reversed(range(len(before))) if _QT.search(before[n].strip())), None)
        return [] if started is None else [_QT.search(before[started].strip())["said"], *before[started + 1 :]]
    if _JAVASCRIPT.search(match.string):
        return [next((line for line in reversed(before) if line and not _JAVASCRIPT.search(line.strip())), "")]
    beside, below = match.string[match.end() :].lstrip(" :"), itertools.takewhile(str.strip, lines[at + 1 : at + 1 + _MOST_LINES])
    below = itertools.takewhile(lambda line: not _place_in(line.strip()), below)
    return [beside, *itertools.takewhile(lambda line: line[0].isspace(), below)] if beside else list(below)


def _of_traceback(lines: list[str]) -> list[str]:
    last = next((at for at in reversed(range(len(lines))) if _FRAME.search(lines[at].strip())), None)
    if last is None:
        return []
    return [next((line for line in lines[last + 1 :] if line and not line[0].isspace()), "")]


def _in_project(match: re.Match, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    file = url2pathname(match["file"]) if match.groupdict().get("url") else match["file"]
    return own_place(file, int(match["line"]), folder, root)


def _own_place_or_named(file: str, line: int, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    """A Mac's sanitizers give the name of a file without its folder: it is the project's only one of that name then."""
    if (place := own_place(file, line, folder, root)) or "/" in file or "\\" in file:
        return place
    there = [path for path in _named(file, root) if own_place(str(path), line, folder, root)]
    return own_place(str(there[0]), line, folder, root) if len(there) == 1 else None


def _named(name: str, root: pathlib.Path) -> Iterator[pathlib.Path]:
    for place, folders, files in os.walk(root):
        relative = pathlib.Path(place).relative_to(root)
        folders[:] = [each for each in folders if names_a_project_file((relative / each).as_posix()) and not is_library(root, str(relative / each))]
        if name in files:
            yield pathlib.Path(place, name)


def own_place(file: str, line: int, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    path = shown(resolve(file, folder), root)
    if names_a_project_file(path) and (root / path).is_file() and not is_library(root, path):
        return path, max(line - 1, 0)
    return None
