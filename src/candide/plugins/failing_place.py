"""Where a C or C++ test failed, as its framework prints it: doctest, Catch2, GoogleTest, Boost.Test and assert()."""

from __future__ import annotations

import pathlib
import re

from candide.core.ansi import strip_ansi
from candide.core.workspace import is_library, names_a_project_file
from candide.plugins.compiler_output import resolve, shown

_FILE = r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\s(][^:()\n]*)"
_PLACES = [
    re.compile(rf"^{_FILE}(?::|\()(?P<line>\d+)\)?: (?:(?:FATAL )?ERROR: |(?:fatal )?error: |Failure\b|FAILED:)"),
    re.compile(rf"^(?:[^:\s]+: )?{_FILE}:(?P<line>\d+): .*\bAssertion [`'].*' failed"),  # glibc's assert
    re.compile(r"^Assertion failed: .*, file (?P<file>[^\n]+?), line (?P<line>\d+)"),  # a Mac's and Windows's
]


def failing_place(output: str, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    """The first line of the project (from 0) that failed. `folder`: where the tests were built."""
    for line in output.splitlines():
        text = strip_ansi(line).strip()
        match = next(filter(None, (pattern.search(text) for pattern in _PLACES)), None)
        path = shown(resolve(match["file"], folder), root) if match else ""
        if names_a_project_file(path) and (root / path).is_file() and not is_library(root, path):
            return path, max(int(match["line"]) - 1, 0)
    return None
