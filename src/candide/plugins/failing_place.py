"""Where a test failed, as its framework prints it: doctest, Catch2, GoogleTest, Boost.Test, Boost.UT, Qt Test, Unity,
Check, Criterion, GLib, assert(), the sanitizers of GCC and clang, a panic of Rust, a trace of JavaScript, an error of Fortran, a traceback of Python; and a VHDL or Verilog test bench, as GHDL and Icarus print it."""

from __future__ import annotations

import itertools
import pathlib
import re
from urllib.request import url2pathname

from candide.core.ansi import strip_ansi
from candide.core.workspace import is_library, names_a_project_file
from candide.plugins.build_model import TestResult
from candide.plugins.compiler_output import resolve, shown

_FILE = r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\s(][^:()\n]*)"
_PLACES = [
    re.compile(rf"^{_FILE}(?::|\()(?P<line>\d+)\)?: (?:(?:FATAL )?ERROR: |(?:fatal )?error: |Failure\b|FAILED:)"),
    re.compile(rf"^(?:[^:\s]+: )?{_FILE}:(?P<line>\d+): .*\bAssertion [`'].*' failed"),  # glibc's assert
    re.compile(r"^Assertion failed: .*, file (?P<file>[^\n]+?), line (?P<line>\d+)"),  # a Mac's and Windows's
    re.compile(rf"^{_FILE}:(?P<line>\d+):\d+:(?:@\w+:\((?:assertion|report) (?:error|failure)\)|error):"),  # GHDL's
    re.compile(rf"^(?:ERROR|FATAL): {_FILE}:(?P<line>\d+): "),  # Icarus's
    re.compile(rf"^Loc: \[{_FILE}\((?P<line>\d+)\)\]"),  # Qt Test's
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?:\w+:FAIL\b|[FE]:|FAILED\b)"),  # Unity's, Check's, Boost.UT's
    re.compile(rf"^\[-+\] {_FILE}:(?P<line>\d+): Assertion"),  # Criterion's
    re.compile(rf"^(?:Bail out! )?(?:\S+:)?ERROR:{_FILE}:(?P<line>\d+):\w+: "),  # GLib's
    re.compile(rf"^{_FILE}:(?P<line>\d+):\d+: runtime error: "),  # UBSan's
    re.compile(rf"^At line (?P<line>\d+) of file {_FILE}"),  # Fortran's
    re.compile(r"^at (?:.+ \(|async )?(?P<url>file://)?(?P<file>(?:[A-Za-z]:|/)[^\n]*?):(?P<line>\d+):\d+\)?$"),  # JavaScript's, a call of its trace
    re.compile(rf"^thread '[^']*' (?:\(\d+\) )?panicked at (?:'.*', )?{_FILE}:(?P<line>\d+):\d+"),  # Rust's
]
_LONGEST = 1000  # letters read of a line
_FRAME = re.compile(r'^File "(?P<file>[^"\n]+)", line (?P<line>\d+)')  # of a traceback, the last call last


def where_failed(result: TestResult, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    return result.failed_at or failing_place(result.output, folder, root)


def failing_place(output: str, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    """The first line of the project (from 0) that failed. `folder`: where the tests were built."""
    lines = [strip_ansi(line).strip()[:_LONGEST] for line in output.splitlines()]
    said = (next(filter(None, (pattern.search(line) for pattern in _PLACES)), None) for line in lines)
    frames = (_FRAME.search(line) for line in reversed(lines))
    places = (_in_project(match, folder, root) for match in itertools.chain(said, frames) if match)
    return next(filter(None, places), None)


def _in_project(match: re.Match, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    file = url2pathname(match["file"]) if match.groupdict().get("url") else match["file"]
    path = shown(resolve(file, folder), root)
    if names_a_project_file(path) and (root / path).is_file() and not is_library(root, path):
        return path, max(int(match["line"]) - 1, 0)
    return None
