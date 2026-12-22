"""Meson's tests as the Tests panel shows them. Pure: a MesonModel in, tests out."""

from __future__ import annotations

from candide.plugins.meson_model import MesonModel, TestResult
from candide.plugins.pytest_model import Test, Tests

_FAILED = ("TIMEOUT", "UNEXPECTEDPASS")  # Meson's own words for a failure


def as_tests(model: MesonModel | None, before: Tests) -> dict[str, Test]:
    """The build folder's tests by name. Meson's log holds the last run only: the results of the
    tests that one left out come from `before`."""
    if model is None:
        return {}
    results = {result.name: _result(result) for result in model.results}
    return {
        test.name: results.get(test.name) or before.get(test.name) or Test(test.name, "") for test in model.tests
    }


def _result(result: TestResult) -> Test:
    bad = result.result in _FAILED
    told = result.result.lower() if bad or result.output else ""
    return Test(
        result.name, "", result="FAIL" if bad else result.result, seconds=result.duration,
        message="\n".join(filter(None, [told, result.output])),
    )
