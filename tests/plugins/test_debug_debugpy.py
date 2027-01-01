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


def test_a_file_that_imports_from_its_own_package_is_debugged(tmp_path):
    (tmp_path / "src/pkg").mkdir(parents=True)
    (tmp_path / "src/pkg/__init__.py").write_text("said = 'hello'\n", encoding="utf-8")
    (tmp_path / "src/pkg/app.py").write_text("from . import said\nprint(said)\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    core.breakpoints.toggle("src/pkg/app.py", 1)
    try:
        assert core.commands.run("debug.file", path="src/pkg/app.py") is None
        _wait(lambda: core.debugger.state.status == "paused")
        assert core.debugger.state.text == "Paused at src/pkg/app.py:2 (breakpoint)"
        assert core.commands.run("debug.continue") is None
        _wait(lambda: core.debugger.state.status == "ended")
        assert core.debugger.state.text == "Debug ended (code 0)"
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


def test_values_of_python_are_written_as_tables(tmp_path):
    (tmp_path / "two.py").write_text("rows = [{'speed': n / 2, 'it\\'s': 'a'} for n in range(5000)]\nanswer = 42\nprint(answer)\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    core.breakpoints.toggle("two.py", 2)
    try:
        assert core.commands.run("debug.file", path="two.py") is None
        _wait(lambda: core.debugger.state.status == "paused")

        out = tmp_path / "out.csv"
        assert core.debugger.write_value("rows", out) == ""
        assert out.read_text().splitlines()[:3] == ["speed,it's", "0.0,a", "0.5,a"] and len(out.read_text().splitlines()) == 5001
        with pytest.raises(ValueError, match="an int is no table"):
            core.debugger.write_value("answer", out)
        with pytest.raises(Exception, match="nothere"):
            core.debugger.write_value("nothere", out)
    finally:
        core.commands.run("debug.stop")
        core.close()


def test_debugpy_stops_a_conditional_breakpoint_once_with_the_condition_true(tmp_path):
    (tmp_path / "loop.py").write_text(
        "total = 0\nfor i in range(6):\n    total += i\nprint(total)\n", encoding="utf-8"
    )
    core = open_workspace(tmp_path)
    stops = []
    core.debugger.observe(lambda state: stops.append(state.stop) if state.status == "paused" else None)
    core.commands.run("debug.edit_breakpoint", path="loop.py", line=2, condition="i == 3")
    try:
        assert core.commands.run("debug.file", path="loop.py") is None
        _wait(lambda: core.debugger.state.status == "paused")

        assert core.commands.run("debug.evaluate", expression="i") == "3"
        assert core.commands.run("debug.continue") is None
        _wait(lambda: core.debugger.state.status == "ended")
        assert sorted(set(stops)) == [1]
        assert core.breakpoints.marks("loop.py") == [(2, "breakpoint-conditional")]
    finally:
        core.commands.run("debug.stop")
        core.close()


def test_debugpy_stops_on_an_uncaught_exception_and_shows_it(tmp_path):
    (tmp_path / "boom.py").write_text("print('before')\nraise ValueError('boom')\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    try:
        assert core.commands.run("debug.file", path="boom.py") is None
        _wait(lambda: core.debugger.state.status == "paused")

        state = core.debugger.state
        assert "uncaught" in [each.id for each in core.exception_filters.offered()]
        assert state.exception == "ValueError: boom"
        assert state.text == "Paused at boom.py:2 (exception): ValueError: boom"
    finally:
        core.commands.run("debug.stop")
        core.close()


def test_debugpy_stops_in_a_pytest_test_even_one_run_in_several_processes(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_x():\n    answer = 42\n    assert answer\n", encoding="utf-8")
    if importlib.util.find_spec("xdist") is not None:
        (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -n 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    core.breakpoints.toggle("test_a.py", 2)
    try:
        assert core.commands.run("debug.test", id="test_a.py::test_x") is None
        _wait(lambda: core.debugger.state.status == "paused")
        assert core.debugger.state.text == "Paused at test_a.py:3 (breakpoint)"
        assert core.commands.run("debug.continue") is None
        _wait(lambda: core.debugger.state.status == "ended")
        assert core.debugger.state.text == "Debug ended (code 0)"
    finally:
        core.commands.run("debug.stop")
        core.close()
