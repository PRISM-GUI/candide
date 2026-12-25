"""A build folder's tests as the Tests panel shows them."""

from __future__ import annotations

import dataclasses
import pathlib
import re

from candide.plugins.build_model import BuildModel, TestResult
from candide.plugins.failing_place import failing_place
from candide.plugins.pytest_model import Test, Tests

_PANIC = re.compile(r"panicked at .+:\d+:\n(.+)")  # what a Rust test says, below the line
_FAILED = ("TIMEOUT", "UNEXPECTEDPASS")  # Meson's own words for a failure


def as_tests(model: BuildModel | None, before: Tests, root: pathlib.Path) -> dict[str, Test]:
    """The build folder's tests by name. Meson's log holds the last run only: the results of the
    tests that one left out come from `before`."""
    if model is None:
        return {}
    results = {result.name: _result(result, failing_place(result.output, model.paths_from, root)) for result in model.results}
    known = {test.name: results.get(test.name) or before.get(test.name) or Test(test.name, "") for test in model.tests}
    return {
        test.name: dataclasses.replace(known[test.name], path=test.path, line=test.line) for test in model.tests
    }


def _result(result: TestResult, failed_at: tuple[str, int] | None) -> Test:
    bad = result.result in _FAILED
    panic = _PANIC.search(result.output)
    told = panic[1] if panic else result.result.lower() if bad or result.output else ""
    return Test(
        result.name, "", result="FAIL" if bad else result.result, seconds=result.duration,
        message="\n".join(filter(None, [told, result.output])), failed_at=failed_at,
    )
