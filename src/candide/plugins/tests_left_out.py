"""The option of a project that says to build its tests, when a build folder leaves them out: `with_tests`, `BUILD_TESTING`,
`DEMO_ENABLE_TESTS`. Tests of the libraries the project brings do not count as its own. Pure."""

from __future__ import annotations

import pathlib
import re

from candide.core.workspace import is_vendored
from candide.plugins.build_model import BuildModel, Option, Test, targets_of

_OFF = {"boolean": False, "feature": "disabled"}
_ON = {"boolean": "true", "feature": "enabled"}
_TESTS = {"test", "tests", "testing", "unittest", "unittests"}
_AROUND = {"with", "build", "enable", "enabled", "unit", "make"}  # any other word is of some tests only, or of a library's
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def tests_option(model: BuildModel, project: str) -> tuple[str, str] | None:
    """The option to change, and its value then; None when the build has tests of the project, or no such option. `project`: its name."""
    if any(_is_own(model, test) for test in model.tests):
        return None
    there = [option for option in model.options if option.type in _OFF and option.value == _OFF[option.type] and _says_tests(option, project)]
    best = min(there, key=lambda option: len(option.name), default=None)
    return None if best is None else (best.name, _ON[best.type])


def _is_own(model: BuildModel, test: Test) -> bool:
    if test.path and (is_vendored(test.path) or "_deps" in pathlib.PurePath(test.path).parts):  # where FetchContent puts libraries
        return False
    made = set(targets_of(model, test))
    parts = [target.part for target in model.targets if target.name in made]
    return not parts or not all(parts)


def _says_tests(option: Option, project: str) -> bool:
    said = _words(option.name)
    return ":" not in option.name and not said.isdisjoint(_TESTS) and said <= _TESTS | _AROUND | _words(pathlib.PurePath(project).name)


def _words(name: str) -> set[str]:
    return {word.lower() for word in _WORD.findall(name)}
