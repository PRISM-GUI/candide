"""The real adapter: debugpy debugging a two-line script. Skipped where debugpy is not installed."""

import importlib.util
import time

import pytest

from candide.core.core import open_workspace

pytestmark = pytest.mark.skipif(importlib.util.find_spec("debugpy") is None, reason="debugpy is not installed")


def _wait(condition, seconds=60.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_debugpy_stops_at_a_breakpoint_shows_a_variable_and_runs_to_the_end(tmp_path):
    (tmp_path / "two.py").write_text("answer = 42\nprint(answer)\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    lines = []
    core.output.observe(lambda event: lines.extend(event.lines))
    core.breakpoints.toggle("two.py", 1)
    try:
        assert core.commands.run("debug.file", path="two.py") is None
        _wait(lambda: core.debugger.state.status == "paused")

        assert core.debugger.state.text == "Paused at two.py:2 (breakpoint)"
        frame = core.debugger.state.frames[0]
        [scope] = [s for s in core.debugger.scopes(frame.id).result(30) if s.name == "Locals"]
        variables = {v.name: v.value for v in core.debugger.variables(scope.ref).result(30)}
        assert variables["answer"] == "42"

        assert core.commands.run("debug.continue") is None
        _wait(lambda: core.debugger.state.status == "ended")
        assert core.debugger.state.text == "Debug ended (code 0)"
        assert "42" in lines
    finally:
        core.commands.run("debug.stop")
        core.close()


def test_debugpy_evaluates_an_expression_in_the_stopped_frame(tmp_path):
    (tmp_path / "two.py").write_text("answer = 42\nprint(answer)\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    core.breakpoints.toggle("two.py", 1)
    try:
        assert core.commands.run("debug.file", path="two.py") is None
        _wait(lambda: core.debugger.state.status == "paused")

        assert core.commands.run("debug.evaluate", expression="answer + 1") == "43"
        frame = core.debugger.state.frames[0]
        result = core.debugger.evaluate("answer", frame.id, "hover").result(30)
        assert (result.value, result.type) == ("42", "int")
    finally:
        core.commands.run("debug.stop")
        core.close()
