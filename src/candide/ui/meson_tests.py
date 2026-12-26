"""A build folder's tests as the Tests panel shows them."""

from __future__ import annotations

import dataclasses
import pathlib

from candide.plugins.build_model import BuildModel, TestResult
from candide.plugins.failing_place import what_failed, where_failed
from candide.plugins.pytest_model import Test, Tests

_MESON = "meson-info"
TIMED_OUT = "timeout"  # how the message of such a failure begins
_FAILED = ("TIMEOUT", "UNEXPECTEDPASS")  # Meson's own words for a failure


def as_tests(model: BuildModel | None, before: Tests, root: pathlib.Path) -> dict[str, Test]:
    """The build folder's tests by name. Meson's log holds the last run only: the results of the
    tests that one left out come from `before`."""
    if model is None:
        return {}
    results = {result.name: _result(result, where_failed(result, model.paths_from, root)) for result in model.results}
    known = {test.name: results.get(test.name) or before.get(test.name) or Test(test.name, "") for test in model.tests}
    return {
        test.name: dataclasses.replace(known[test.name], path=test.path, line=test.line) for test in model.tests
    }


def suites_of(model: BuildModel | None) -> dict[str, str]:
    """The suite, or the label, that each test is listed under; {} when that would tell none apart.
    simplify: a test of several is under the first only; a tree with a row for each needs rows with an id of their own."""
    if model is None:
        return {}
    first = {test.name: test.suites[0] for test in model.tests if test.suites}
    if (model.folder / _MESON).is_dir():  # "project:suite", or the project alone
        alone = len({suite.partition(":")[0] for suite in first.values()}) == 1
        named = {name: suite.partition(":")[2] if alone else suite.replace(":", ": ") for name, suite in first.items()}
        first = {name: suite for name, suite in named.items() if suite}
    return first if len(set(first.values())) > 1 or 0 < len(first) < len(model.tests) else {}


def _result(result: TestResult, failed_at: tuple[str, int] | None) -> Test:
    bad = result.result in _FAILED
    told = result.message or what_failed(result.output) or (result.result.lower() if bad or result.output else "")
    return Test(
        result.name, "", result="FAIL" if bad else result.result, seconds=result.duration,
        message="\n".join(filter(None, [told, result.output])), failed_at=failed_at,
    )
