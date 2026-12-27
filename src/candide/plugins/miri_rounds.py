"""The tests of a program of Rust, run in Miri. It stops the whole program at the first thing it finds: the tests run again without
those that have a result, until it stops no more."""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterable

from candide.core.facts import Fact
from candide.plugins import miri
from candide.plugins.build_model import TestResult
from candide.plugins.cargo_messages import Messages
from candide.plugins.failing_place import own_place
from candide.plugins.go_messages import error_at
from candide.plugins.meson_jobs import RunResult

_FAILED = "FAIL"


def in_rounds(
    ran: Callable[[list[str]], tuple[RunResult, list[str]]], read: Callable[[Iterable[str]], list[TestResult]], crate: str
) -> tuple[list[TestResult], list[RunResult]]:
    """`ran`: one run with these words at its end, and its lines. `read`: the results that the lines tell. `crate`: what its tests' names begin with."""
    known: dict[str, TestResult] = {}
    runs: list[RunResult] = []
    while True:
        without = [word for name in known for word in ("--skip", name.removeprefix(f"{crate}::"))]
        run, lines = ran(["--", "--exact", *without] if without else [])
        runs.append(run)
        stopped = miri.stopped_at(lines)
        found = {result.name: result for result in read(lines)}
        if run.cancelled or stopped is None or f"{crate}::{stopped.test}" in known:
            return [*known.values(), *(result for name, result in found.items() if name not in known)], runs
        # why a test failed is said once all have run: such a one runs again
        known |= {name: result for name, result in found.items() if result.result != _FAILED}
        known[f"{crate}::{stopped.test}"] = _result(f"{crate}::{stopped.test}", stopped)


def _result(name: str, stopped: miri.Stopped) -> TestResult:
    if stopped.unsupported:
        return TestResult(name, "SKIP", 0.0, message=f"Miri cannot run it: {stopped.said}")
    return TestResult(name, _FAILED, 0.0, stopped.output, stopped.said)


class MiriMessages(Messages):
    """Of all the runs: what cargo said of a crate that it could not build, and the memory that was never freed, which Miri says of no test. What it says of a test is in its result."""

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        place_of = functools.partial(own_place, folder=self._named_from, root=self._root)
        for leak in miri.leaks_of(text, place_of):
            fact = error_at(leak.place, leak.said, leak.notes)
            self._found.setdefault((fact.location, fact.message), fact)
        if failed and not miri.is_from_miri(text):
            for fact in self._cargos_own(text):
                self._found.setdefault((fact.location, fact.message), fact)
        return list(self._found.values())
