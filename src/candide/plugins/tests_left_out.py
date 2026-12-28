"""The option of a project that says to build its tests, when a build folder leaves them out: `with_tests`, `BUILD_TESTING`,
`DEMO_ENABLE_TESTS`. Tests of the libraries the project brings do not count as its own. Pure."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Callable

from candide.core.workspace import is_vendored
from candide.plugins.build_model import BuildModel, Option, Test, targets_of

_OFF = {"boolean": False, "feature": "disabled"}
_ON = {"boolean": "true", "feature": "enabled"}
_OF_A_FEATURE = {"enabled", "disabled", "auto"}  # `auto`: off here when what the tests need is not installed
_TESTS = {"test", "tests", "testing", "unittest", "unittests"}
_AROUND = {"with", "build", "enable", "enabled", "unit", "make"}  # any other word is of some tests only, or of a library's
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


_OF_CTEST = "BUILD_TESTING"  # include(CTest) makes it: the project need not name it


def tests_option(model: BuildModel, project: str, is_its_own: Callable[[str], bool] = lambda _option: True) -> tuple[str, str] | None:
    """The option to change, and its value then; None when the build has tests of the project, or no such option. `project`: its name.
    `is_its_own`: whether the project declares an option; with CMake, those of its libraries are beside its own."""
    if any(_is_own(model, test) for test in model.tests):
        return None
    off = [option for option in model.options if _is_off(option) or (_kind(option) == "feature" and option.value == "auto" and not model.tests)]
    of_a_part = [option for option in off if not model.tests and _says_a_parts_tests(option)]  # as googletest's gtest_build_tests: better than none
    by_length = [*sorted(filter(lambda option: _says_tests(option, project), off), key=_length), *sorted(of_a_part, key=_length)]
    best = next((option for option in by_length if option.name == _OF_CTEST or is_its_own(option.name)), None)
    return None if best is None else (best.name, _ON[_kind(best)])


def _kind(option: Option) -> str:
    """Meson calls a feature a choice between its three words."""
    return "feature" if set(option.choices) == _OF_A_FEATURE else option.type


def _is_off(option: Option) -> bool:
    kind = _kind(option)
    return kind in _OFF and option.value == _OFF[kind]


def _is_own(model: BuildModel, test: Test) -> bool:
    if test.path and (is_vendored(test.path) or "_deps" in pathlib.PurePath(test.path).parts):  # where FetchContent puts libraries
        return False
    made = set(targets_of(model, test))
    parts = [target.part for target in model.targets if target.name in made]
    return not parts or not all(parts)


def _says_tests(option: Option, project: str) -> bool:
    said = _words(option.name)
    return ":" not in option.name and not said.isdisjoint(_TESTS) and said <= _TESTS | _AROUND | _words(pathlib.PurePath(project).name)


def _says_a_parts_tests(option: Option) -> bool:
    said = _words(option.name)
    return ":" not in option.name and not said.isdisjoint(_TESTS) and not said.isdisjoint(_AROUND)


def _length(option: Option) -> int:
    return len(option.name)


def _words(name: str) -> set[str]:
    return {word.lower() for word in _WORD.findall(name)}
