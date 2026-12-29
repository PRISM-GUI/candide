import dataclasses
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
from concurrent.futures import Future

import pytest
from conftest import process_alive as _alive
from tests_helpers_toolchain import write

from candide.core import processes, setup
from candide.core.ansi import COLOUR_ENV
from candide.core.thread_waits import Wait
from candide.core.trust import Trust
from candide.core.core import open_workspace
from candide.core.languages import Debugger
from candide.core.workspace import BuildFolder
from candide.plugins.meson_jobs import RunResult
from candide.plugins.build_model import BuildModel, Target, Test
from candide.plugins.debug import DebugPlugin, NoDebugger, language_of_running

FAKE = str(pathlib.Path(__file__).parent.parent / "dap" / "fake_adapter.py")
_opened = []


@pytest.fixture(autouse=True)
def _close_cores():
    yield
    while _opened:
        core = _opened.pop()
        if "debug.stop" in {info.name for info in core.commands.list()}:
            core.commands.run("debug.stop")
        core.close()


@pytest.fixture
def log(tmp_path, monkeypatch):
    path = tmp_path / "dap.log"
    monkeypatch.setenv("FAKE_DAP_LOG", str(path))
    return lambda: [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _core(root, language="python", launch=None):
    core = open_workspace(root)
    _opened.append(core)
    return with_fake_debugger(core, language, launch)


def with_fake_debugger(core, language="python", launch=None):
    fake = Debugger(
        "fake",
        [sys.executable, FAKE],
        launch or {"request": "launch", "program": "{path}", "cwd": "{root}", "python": "{project_python}"},
    )
    languages = core.languages._languages
    for index, each in enumerate(languages):
        if each.name == language:
            languages[index] = dataclasses.replace(each, debuggers=[fake])
    return core


def _wait(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def _status(core):
    return core.debugger.state.status


def _paused(core):
    _wait(lambda: _status(core) == "paused")


def _debug(core, tmp_path, **launch):
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n", encoding="utf-8")
    core.breakpoints.toggle("a.py", 1)
    assert core.commands.run("debug.file", path="a.py") is None
    _paused(core)


def test_debug_file_launches_the_file_and_stops_at_its_breakpoint(tmp_path, log):
    core = _core(tmp_path)

    _debug(core, tmp_path)

    assert core.debugger.state.text == "Paused at a.py:2 (breakpoint)"
    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch == {"program": str(core.workspace.root / "a.py"), "cwd": str(core.workspace.root), "python": sys.executable, "env": COLOUR_ENV}


def _shown(events):
    return [
        line
        for event in events
        for line in (
            [f"$ {event.title}"] if event.kind == "start"
            else event.lines if event.kind == "lines"
            else [event.summary]
        )
    ]


def test_the_program_output_shows_in_the_run_panel_from_start_to_end(tmp_path, log):
    core = _core(tmp_path)
    events = []
    core.output.observe(events.append)
    _debug(core, tmp_path)

    core.commands.run("debug.continue")
    _wait(lambda: _status(core) == "ended")

    shown = _shown(events)
    assert {event.channel for event in events} == {"run"}
    assert shown == [f"$ Debugging a.py with {sys.executable}", "hello", "Debug ended (code 0)"]


def test_stepping_commands_move_to_the_next_stop(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    for command, line in (("debug.step_over", 3), ("debug.step_into", 4), ("debug.step_out", 5)):
        assert core.commands.run(command) is None
        _wait(lambda: core.debugger.state.text.startswith(f"Paused at a.py:{line}"))


def test_pause_then_a_stop_shows_where_the_program_is(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.pause") is None

    _wait(lambda: core.debugger.state.text.endswith("(pause)"))


def test_a_command_that_needs_a_stop_says_so_when_there_is_none(tmp_path, log):
    core = _core(tmp_path)

    assert core.commands.run("debug.continue") == "Not paused"
    assert core.commands.run("debug.step_over") == "Not paused"
    assert core.commands.run("debug.pause") == "Nothing is debugged"


def test_stop_ends_the_session_and_says_so(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.stop") == "stopped"

    assert core.debugger.state.text == "Debug stopped"
    assert core.commands.run("debug.stop") == "Nothing is running"


def test_a_breakpoint_toggled_during_the_session_reaches_the_adapter(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    before = [each["command"] for each in log()].count("setBreakpoints")

    core.breakpoints.toggle("a.py", 7)

    _wait(lambda: [each["command"] for each in log()].count("setBreakpoints") == before + 1)
    last = [each["arguments"] for each in log() if each["command"] == "setBreakpoints"][-1]
    assert last["breakpoints"] == [{"line": 2}, {"line": 8}]


def test_a_new_debug_session_ends_the_one_before_it(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    states = []
    core.debugger.observe(states.append)

    core.commands.run("debug.file", path="a.py")

    _wait(lambda: [state.status for state in states][-1:] == ["paused"])
    assert [state.text for state in states][0] == "Debug stopped"


def test_the_variables_of_the_stopped_frame_come_from_the_session(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    frame = core.debugger.state.frames[0]

    [scope] = core.debugger.scopes(frame.id).result(10)
    names = [variable.name for variable in core.debugger.variables(scope.ref).result(10)]

    assert names == ["x", "point"]


def test_the_build_folders_python_paths_reach_the_program_as_its_environment(tmp_path, log, monkeypatch):
    monkeypatch.delenv("PYTHONPATH", raising=False)
    core = _core(tmp_path)
    paths = [tmp_path / "builddir" / "bindings"]
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", None, paths))

    _debug(core, tmp_path)

    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch["env"] == {**COLOUR_ENV, "PYTHONPATH": str(paths[0])}


def test_a_file_of_a_language_with_no_debugger_says_so(tmp_path, log):
    (tmp_path / "notes.txt").write_text("hi\n", encoding="utf-8")
    core = _core(tmp_path)

    assert core.commands.run("debug.file", path="notes.txt") == "No way to debug .txt files"


def test_a_debugger_that_is_not_installed_says_so(tmp_path, log):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = _core(tmp_path)
    languages = core.languages._languages
    missing = Debugger("ghost", ["no-such-adapter-anywhere"], {})
    index = next(i for i, each in enumerate(languages) if each.name == "python")
    languages[index] = dataclasses.replace(languages[index], debuggers=[missing])

    assert core.commands.run("debug.file", path="a.py") == "No debugger for Python is installed"


def test_a_language_that_did_not_load_gets_an_answer_not_a_crash(tmp_path):
    core = _core(tmp_path)
    core.languages._languages = [each for each in core.languages._languages if each.name != "python"]

    said = core.debug_kernel("Kernel", lambda _port: None, lambda: None, lambda: None)

    assert isinstance(said, NoDebugger) and said == "No debugger for Python is installed"


def test_a_cpp_file_cannot_be_debugged_directly_only_through_its_target(tmp_path, log):
    (tmp_path / "main.cpp").write_text("int main() {}\n", encoding="utf-8")
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})

    assert core.commands.run("debug.file", path="main.cpp") == "C++ files are debugged through a target"


def _meson(core, build, exit_code=0, calls=None):
    model = BuildModel(build, targets=(Target("hello", "executable", "id1", ("hello",)),))

    def build_target(target):
        calls.append(target)
        return RunResult(f"meson compile {target}", exit_code, False, 0.1)

    core.commands.command("meson.model")(lambda: model)
    core.commands.command("meson.build_target")(build_target)


def test_debug_target_builds_it_then_debugs_its_executable_in_the_build_folder(tmp_path, log):
    build = tmp_path / "builddir"
    build.mkdir()
    (build / "hello").write_text("", encoding="utf-8")
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    calls = []
    _meson(core, build, calls=calls)

    assert core.commands.run("debug.target", target="hello") is None
    _paused(core)

    assert calls == ["hello"]
    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch == {"program": str(build / "hello"), "cwd": str(build), "env": COLOUR_ENV}


def test_a_pytest_test_is_debugged_once_the_modules_it_imports_are_built(tmp_path, log):
    core = _core(tmp_path)
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", None, [tmp_path / "builddir"]))
    results = [RunResult("meson compile", 1, False, 0.1), RunResult("meson compile", 0, False, 0.1)]
    core.commands.command("meson.model")(lambda: None)
    core.commands.command("meson.build")(lambda: results.pop(0))

    assert core.commands.run("debug.test", id="test_a.py").startswith("Not started") and not _requests(log, "launch")
    assert core.commands.run("debug.test", id="test_a.py") is None
    assert _launched(core, log)["env"]["CANDIDE_BUILT"].startswith(str(tmp_path / "builddir")) and not results


def test_a_test_of_the_build_is_debugged_as_the_build_tool_runs_it(tmp_path, log):
    build = tmp_path / "builddir"
    (build / "data").mkdir(parents=True)
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    calls = []
    hello = str(build / "hello")
    tests = (
        Test("quick", command=(hello, "--fast"), folder=str(build / "data"), environment=(("MODE", "x"),)),
        Test("script", command=("/usr/bin/python3", "check.py", hello)),
        Test("unbuilt"),
    )
    model = BuildModel(build, targets=(Target("hello", "executable", "id", ("hello",)),), tests=tests)
    _meson(core, build, calls=calls)
    del core.commands._commands["meson.model"]
    core.commands.command("meson.model")(lambda: model)

    assert "started by python3" in core.commands.run("debug.build_test", name="script")
    assert "before the project is built" in core.commands.run("debug.build_test", name="unbuilt")
    assert "is named gone" in core.commands.run("debug.build_test", name="gone")
    assert calls == []
    assert core.commands.run("debug.build_test", name="quick") is None
    _paused(core)

    assert calls == ["hello"]
    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch == {"program": hello, "cwd": str(build / "data"), "args": ["--fast"], "env": {"MODE": "x"}}


JS_LAUNCH = {"request": "launch", "program": "{path}", "cwd": "{root}", "runtimeExecutable": "{node}"}
JS_FILES = {
    "package.json": '{"scripts": {"start": "node a.mjs", "test": "node --test"}}', "a.mjs": "",
    "a.test.mjs": "import { test } from 'node:test';\ntest('adds', () => {});\n",
}


def _js(root, trusted=True):
    core = _core(write(root, JS_FILES, trusted=trusted), "javascript", JS_LAUNCH)
    if trusted:
        _wait(lambda: core.commands.run("node.model").tests)
    return core


def _launched(core, log, count=1):
    _wait(lambda: len(_requests(log, "launch")) == count)
    _paused(core)
    return _requests(log, "launch")[-1]


def test_a_file_a_script_and_a_test_of_javascript(tmp_path, log):
    core = _js(tmp_path)
    assert core.commands.run("debug.file", path="a.mjs") is None
    file = _launched(core, log)
    assert file["program"] == str(tmp_path / "a.mjs") and pathlib.Path(file["runtimeExecutable"]).stem == "node"
    assert core.commands.run("debug.target", target="start") is None
    script = _launched(core, log, 2)
    assert script["runtimeArgs"][-3:] == ["run", "start", "--"] and "program" not in script and script["cwd"] == str(tmp_path)
    assert core.commands.run("debug.build_test", name="a.test.mjs::adds") is None
    test = _launched(core, log, 3)
    assert test["runtimeArgs"] == ["--test", "a.test.mjs"] and "program" not in test


def test_javascript_is_refused_where_others_could_reach_its_debugger(tmp_path, monkeypatch):
    monkeypatch.delattr("socket.AF_UNIX", raising=False)  # some Windows builds have none to delete
    core = open_workspace(write(tmp_path, JS_FILES))
    _opened.append(core)
    _wait(lambda: core.commands.run("node.model").tests)
    for command, about in (("file", {"path": "a.mjs"}), ("target", {"target": "start"}), ("build_test", {"name": "a.test.mjs::adds"})):
        said = core.commands.run(f"debug.{command}", **about)
        assert "not debugged on Windows yet" in said and not isinstance(said, NoDebugger)  # else the window offers to install it
    javascript = core.languages.get("javascript")
    titles = [check.title for check in setup.checks([javascript], build="node", python=False, on_github=False)]
    assert not any("debugger" in title for title in titles) and core.debugger.state.status == "idle"


def test_a_web_application_is_debugged_while_it_serves(tmp_path, log):
    (tmp_path / "hello.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
    core = _core(tmp_path)
    assert core.commands.run("debug.file", path="hello.py") is None
    asked = _launched(core, log)
    assert asked["module"] == "flask" and asked["args"] == ["--app", "hello.py:app", "run", "--no-reload"] and "program" not in asked


def test_a_script_is_debugged_as_the_user_runs_it(tmp_path, log):
    core = _js(tmp_path)
    core.commands.run("run.set_options", program="target:start", arguments="--fast", variables="A=1")
    assert core.commands.run("debug.target", target="start") is None
    script = _launched(core, log)
    assert script["env"]["A"] == "1" and script["args"] == ["--fast"]


def test_nothing_of_a_folder_that_is_not_trusted_is_debugged(tmp_path, log):
    core = _js(tmp_path, trusted=False)
    core.commands.run("debug.target", target="start")
    with pytest.raises(Exception, match="trust"):
        core.commands.run("debug.build_test", name="a.test.mjs::adds")
    assert log() == []


def test_a_failed_build_does_not_start_the_debugger(tmp_path, log):
    build = tmp_path / "builddir"
    build.mkdir()
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    _meson(core, build, exit_code=1, calls=[])

    assert core.commands.run("debug.target", target="hello") == "Not started: failed (0.1 s)"
    assert _status(core) == "idle"


def test_stop_during_the_build_of_a_target_cancels_it(tmp_path, log):
    build = tmp_path / "builddir"
    build.mkdir()
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    model = BuildModel(build, targets=(Target("hello", "executable", "id1", ("hello",)),))
    building, cancelled = threading.Event(), threading.Event()

    def build_target(target):
        building.set()
        cancelled.wait(10)
        return RunResult("meson compile", 0, False, 0.1)

    core.commands.command("meson.model")(lambda: model)
    core.commands.command("meson.build_target")(build_target)
    core.commands.command("meson.cancel")(cancelled.set)
    results = []
    worker = threading.Thread(target=lambda: results.append(core.commands.run("debug.target", target="hello")))
    worker.start()
    assert building.wait(10)

    assert core.commands.run("debug.stop") == "stopped"
    worker.join(10)

    assert results == ["stopped"]
    assert _status(core) == "idle"


def test_a_debug_session_ends_a_program_the_run_panel_is_running(tmp_path, log):
    (tmp_path / "sleep.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    core = _core(tmp_path)
    events = []
    core.output.observe(events.append)
    started = threading.Event()
    core.output.observe(lambda event: started.set() if event.kind == "start" else None)
    worker = threading.Thread(target=core.commands.run, args=("run.file",), kwargs={"path": "sleep.py"})
    worker.start()
    assert started.wait(10)

    _debug(core, tmp_path)
    worker.join(10)

    assert not worker.is_alive()
    assert [event.summary for event in events if event.kind == "finish"] == ["stopped"]


def test_installing_a_debugger_installs_its_pip_project(tmp_path, monkeypatch):
    installed = []
    monkeypatch.setattr("candide.core.tools.install", installed.append)
    core = open_workspace(tmp_path)
    _opened.append(core)

    result = core.commands.run("debug.install_adapter", language="python", adapter="debugpy")

    assert installed == ["debugpy"]
    assert result == "debugpy installed"


def test_pressing_debug_twice_while_it_starts_leaves_nothing_of_the_first_behind(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_SLEEP", "0.5")
    monkeypatch.setenv("FAKE_DAP_CHILD", str(tmp_path / "pids"))
    core = _core(tmp_path)
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n", encoding="utf-8")

    core.commands.run("debug.file", path="a.py")
    core.commands.run("debug.file", path="a.py")
    _paused(core)
    core.commands.run("debug.stop")
    time.sleep(2)

    pids = [int(line) for line in (tmp_path / "pids").read_text().split()]
    assert pids and not any(_alive(pid) for pid in pids)


def test_toggle_breakpoint_without_arguments_uses_the_current_editor_line(tmp_path, log):
    core = _core(tmp_path)
    core.current_line = lambda: ("a.py", 3)

    assert core.commands.run("debug.toggle_breakpoint") == "set"
    assert core.breakpoints.lines("a.py") == [3]
    assert core.commands.run("debug.toggle_breakpoint") == "cleared"


def test_toggle_breakpoint_without_arguments_and_no_editor_says_so(tmp_path, log):
    core = _core(tmp_path)

    assert core.commands.run("debug.toggle_breakpoint") == "Open a file first"


def test_toggle_breakpoint_takes_an_absolute_path_as_the_editors_key(tmp_path, log):
    core = _core(tmp_path)

    core.commands.run("debug.toggle_breakpoint", path=str(core.workspace.root / "src" / "a.py"), line=1)

    assert core.breakpoints.paths() == ["src/a.py"]


def test_debug_file_launches_with_the_virtualenv_python_of_the_workspace(tmp_path, log):
    (tmp_path / "env" / "bin").mkdir(parents=True)
    (tmp_path / "env" / "pyvenv.cfg").write_text("")
    (tmp_path / "env" / "bin" / "python").write_text("")
    core = _core(tmp_path)
    events = []
    core.output.observe(events.append)

    _debug(core, tmp_path)

    python = str(core.workspace.root / "env" / "bin" / "python")
    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch["python"] == python
    assert events[0].title == f"Debugging a.py with {python}"


def test_a_script_that_names_its_packages_is_debugged_with_them_once_it_ran(tmp_path, log, monkeypatch):
    ran = tmp_path / "cache" / "environments-v2" / "a-1f"
    monkeypatch.setattr("candide.plugins.debug.script_python", lambda script, root: ran / "bin" / "python" if ran.exists() else None)
    (tmp_path / "a.py").write_text("# /// script\n# dependencies = []\n# ///\none = 1\n")
    core = _core(tmp_path)
    assert "run it once" in core.commands.run("debug.file", path="a.py")
    assert log() == []
    ran.mkdir(parents=True)
    core.breakpoints.toggle("a.py", 3)
    assert core.commands.run("debug.file", path="a.py") is None
    _paused(core)
    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch["python"] == str(ran / "bin" / "python")


def test_the_evaluate_command_answers_the_text_of_an_expression_in_the_top_frame(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.evaluate", expression="x + 1") == "2"

    request = next(r for r in log() if r["command"] == "evaluate")
    assert request["arguments"] == {"expression": "x + 1", "frameId": 1000, "context": "repl"}


def test_the_evaluate_command_uses_the_frame_the_window_selected(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.debugger.frame_id = 1001

    assert core.commands.run("debug.evaluate", expression="x") == "100"


def test_the_evaluate_command_raises_the_adapters_error_and_refuses_when_not_paused(tmp_path, log):
    from candide.dap.connection import DapError

    core = _core(tmp_path)
    assert core.commands.run("debug.evaluate", expression="x") == "Not paused"
    _debug(core, tmp_path)

    with pytest.raises(DapError, match="NameError"):
        core.commands.run("debug.evaluate", expression="boom")


def test_watches_are_added_once_and_removed_by_their_commands(tmp_path):
    core = _core(tmp_path)

    assert core.commands.run("debug.add_watch", expression="x") == "added"
    assert core.commands.run("debug.add_watch", expression="x") == "already watched"
    assert core.debugger.watches == ["x"]
    assert core.commands.run("debug.remove_watch", expression="x") == "removed"
    assert core.commands.run("debug.remove_watch", expression="x") == "not watched"
    assert core.debugger.watches == []


def test_the_inline_values_command_turns_them_off_and_on(tmp_path):
    core = _core(tmp_path)

    assert core.debugger.inline_values is True
    assert core.commands.run("debug.toggle_inline_values") == "off"
    assert core.debugger.inline_values is False
    assert core.commands.run("debug.toggle_inline_values") == "on"


def test_an_evaluate_that_never_answers_says_so_instead_of_an_empty_timeout(tmp_path, log, monkeypatch):
    from candide.plugins import debug as debug_plugin

    monkeypatch.setenv("FAKE_DAP_GATED", "evaluate")
    monkeypatch.setenv("FAKE_DAP_GATE", str(tmp_path / "never"))
    monkeypatch.setattr(debug_plugin, "_EVALUATE_TIMEOUT", 0.3)
    core = _core(tmp_path)
    _debug(core, tmp_path)

    with pytest.raises(TimeoutError, match="did not answer"):
        core.commands.run("debug.evaluate", expression="x")


def _requests(log, command):
    return [each["arguments"] for each in log() if each["command"] == command]


def test_edit_breakpoint_sets_a_condition_and_creates_the_breakpoint(tmp_path):
    core = _core(tmp_path)

    result = core.commands.run("debug.edit_breakpoint", path="a.py", line=3, condition="i == 3")

    assert "i == 3" in result
    assert core.breakpoints.get("a.py", 3).condition == "i == 3"


def test_edit_breakpoint_with_an_empty_condition_clears_it(tmp_path):
    core = _core(tmp_path)
    core.breakpoints.edit("a.py", 3, condition="i == 3")

    core.commands.run("debug.edit_breakpoint", path="a.py", line=3, condition="")

    assert core.breakpoints.get("a.py", 3).condition == ""
    assert core.breakpoints.lines("a.py") == [3]


def test_edit_breakpoint_sets_a_hit_count_and_leaves_the_condition(tmp_path):
    core = _core(tmp_path)
    core.breakpoints.edit("a.py", 3, condition="i == 3")

    core.commands.run("debug.edit_breakpoint", path="a.py", line=3, hit_condition=">= 2")

    assert core.breakpoints.get("a.py", 3).condition == "i == 3"
    assert core.breakpoints.get("a.py", 3).hit_condition == ">= 2"


def test_edit_breakpoint_without_a_line_acts_on_the_caret_line(tmp_path):
    core = _core(tmp_path)
    core.current_line = lambda: ("a.py", 2)

    core.commands.run("debug.edit_breakpoint", condition="x")

    assert core.breakpoints.get("a.py", 2).condition == "x"


def test_edit_breakpoint_with_no_editor_says_so(tmp_path):
    core = _core(tmp_path)

    assert core.commands.run("debug.edit_breakpoint", condition="x") == "Open a file first"


def test_add_logpoint_sets_the_message_and_an_empty_one_clears_it(tmp_path):
    core = _core(tmp_path)

    core.commands.run("debug.add_logpoint", path="a.py", line=1, message="x is {x}")
    assert core.breakpoints.marks("a.py") == [(1, "logpoint")]

    core.commands.run("debug.add_logpoint", path="a.py", line=1, message="")
    assert core.breakpoints.marks("a.py") == [(1, "breakpoint")]


def test_toggle_breakpoint_enabled_flips_it_and_says_when_there_is_none(tmp_path):
    core = _core(tmp_path)
    core.breakpoints.toggle("a.py", 1)

    assert core.commands.run("debug.toggle_breakpoint_enabled", path="a.py", line=1) == "disabled"
    assert core.breakpoints.marks("a.py") == [(1, "breakpoint-disabled")]
    assert core.commands.run("debug.toggle_breakpoint_enabled", path="a.py", line=1) == "enabled"
    assert core.commands.run("debug.toggle_breakpoint_enabled", path="a.py", line=5) == "No breakpoint on that line"


def test_a_condition_edited_while_debugging_is_sent_to_the_adapter(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsConditionalBreakpoints")
    core = _core(tmp_path)
    _debug(core, tmp_path)

    core.commands.run("debug.edit_breakpoint", path="a.py", line=1, condition="two == 2")

    _wait(lambda: len(_requests(log, "setBreakpoints")) == 2)
    assert _requests(log, "setBreakpoints")[-1]["breakpoints"] == [{"line": 2, "condition": "two == 2"}]


def test_a_breakpoint_disabled_while_debugging_is_withdrawn_from_the_adapter(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    core.commands.run("debug.toggle_breakpoint_enabled", path="a.py", line=1)

    _wait(lambda: len(_requests(log, "setBreakpoints")) == 2)
    assert _requests(log, "setBreakpoints")[-1]["breakpoints"] == []


def test_the_verification_is_forgotten_when_the_session_ends(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_UNVERIFIED", "2")
    core = _core(tmp_path)
    _debug(core, tmp_path)
    _wait(lambda: core.breakpoints.marks("a.py") == [(1, "breakpoint-disabled")])

    core.commands.run("debug.stop")

    _wait(lambda: core.breakpoints.marks("a.py") == [(1, "breakpoint")])


def test_a_move_acts_on_the_selected_thread(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.debugger.thread_id = 2

    assert core.commands.run("debug.step_over") is None

    _wait(lambda: _requests(log, "next"))
    assert _requests(log, "next") == [{"threadId": 2}]


def test_a_move_acts_on_the_stopped_thread_when_none_was_selected(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    core = _core(tmp_path)
    _debug(core, tmp_path)

    core.commands.run("debug.continue")

    _wait(lambda: _requests(log, "continue"))
    assert _requests(log, "continue") == [{"threadId": 1}]


def test_a_new_stop_selects_the_stopped_thread_again(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.debugger.thread_id = 2

    core.commands.run("debug.step_over")
    _wait(lambda: core.debugger.state.stop == 2)

    assert core.debugger.thread_id is None


def test_a_step_by_one_instruction_says_the_granularity(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsSteppingGranularity")
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.step_over_instruction") is None
    _wait(lambda: _requests(log, "next"))
    assert _requests(log, "next") == [{"threadId": 1, "granularity": "instruction"}]
    _paused(core)

    assert core.commands.run("debug.step_instruction") is None
    _wait(lambda: _requests(log, "stepIn"))
    assert _requests(log, "stepIn") == [{"threadId": 1, "granularity": "instruction"}]


def test_a_debugger_that_does_not_step_by_instruction_says_so(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.step_over_instruction") == "This debugger does not step by instruction"
    assert core.commands.run("debug.step_instruction") == "This debugger does not step by instruction"
    assert "next" not in _commands(log) and "stepIn" not in _commands(log)


def test_a_step_by_instruction_without_a_stopped_program_says_so(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsSteppingGranularity")
    core = _core(tmp_path)

    assert core.commands.run("debug.step_over_instruction") == "Not paused"


def _disassembling(monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsDisassembleRequest")
    monkeypatch.setenv("FAKE_DAP_POINTER", "0x401136")
    monkeypatch.setenv("FAKE_DAP_START", "0x401136")


def test_the_instructions_round_the_stop_are_one_a_line_with_the_place_where_it_changes(tmp_path, log, monkeypatch):
    _disassembling(monkeypatch)
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.instructions", before=2, after=3) == "\n".join([
        "\u2192 0x401136  mov eax, 0x401136    a.py:12",
        "  0x40113a  mov eax, 0x40113a",
        "  0x40113e  mov eax, 0x40113e    a.py:13",
        "  0x401142  mov eax, 0x401142",
    ])


def test_the_paths_of_the_instructions_are_relative_to_the_project(tmp_path, log, monkeypatch):
    _disassembling(monkeypatch)
    source = tmp_path / "src" / "b.c"
    source.parent.mkdir()
    source.write_text("int main(void) {}\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_DAP_DISASSEMBLED", str(source))
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert "src/b.c:12" in core.commands.run("debug.instructions", before=1, after=1)


def test_the_instructions_asked_for_are_no_more_than_two_hundred_each(tmp_path, log, monkeypatch):
    _disassembling(monkeypatch)
    core = _core(tmp_path)
    _debug(core, tmp_path)

    core.commands.run("debug.instructions", before=1000, after=1000)

    assert _requests(log, "disassemble") == [
        {"memoryReference": "0x401136", "instructionOffset": -200, "instructionCount": 401, "resolveSymbols": True}
    ]


def test_a_debugger_that_shows_no_instructions_says_so(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.instructions") == "This debugger does not show the program's instructions"
    assert "disassemble" not in _commands(log)


def test_the_instructions_without_a_stopped_program_say_so(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsDisassembleRequest")
    core = _core(tmp_path)

    assert core.commands.run("debug.instructions") == "Not paused"


def test_another_threads_frames_are_read_through_the_debugger(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    core = _core(tmp_path)
    _debug(core, tmp_path)

    frames = core.debugger.frames(2).result(10)

    assert [frame.name for frame in frames] == ["work", "run"]


def test_clearing_a_condition_on_a_line_without_a_breakpoint_makes_none(tmp_path):
    core = _core(tmp_path)

    result = core.commands.run("debug.edit_breakpoint", path="a.py", line=3, condition="")

    assert result == "No breakpoint on that line"
    assert core.breakpoints.lines("a.py") == []


def _commands(log):
    return [entry["command"] for entry in log()]


def _filter_requests(log):
    return [entry["arguments"]["filters"] for entry in log() if entry["command"] == "setExceptionBreakpoints"]


def test_toggling_an_exception_filter_flips_it_and_tells_the_adapter(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_FILTERS", "raised:Raised Exceptions:0,uncaught:Uncaught Exceptions:1")
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.toggle_exception_filter", filter_id="raised") == "on"

    _wait(lambda: len(_filter_requests(log)) == 2)
    assert _filter_requests(log)[-1] == ["raised", "uncaught"]
    assert core.commands.run("debug.toggle_exception_filter", filter_id="raised") == "off"


def test_toggling_a_filter_without_a_session_says_there_is_none(tmp_path):
    core = _core(tmp_path)

    assert core.commands.run("debug.toggle_exception_filter", filter_id="raised") == "No debug session is running: the adapter offers the filters"


def test_toggling_a_filter_the_running_adapter_does_not_offer_says_so(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.toggle_exception_filter", filter_id="raised") == "No exception filter 'raised'"


def test_the_filters_are_offered_only_while_a_session_runs(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_FILTERS", "raised:Raised Exceptions:0")
    core = _core(tmp_path)
    _debug(core, tmp_path)
    assert [each.id for each in core.exception_filters.offered()] == ["raised"]

    core.commands.run("debug.stop")

    _wait(lambda: core.exception_filters.offered() == [])


def test_restart_without_the_adapters_help_stops_and_starts_the_same_configuration(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.debugger.add_watch("x")

    core.commands.run("debug.restart")

    _wait(lambda: _commands(log).count("initialize") == 2 and _status(core) == "paused")
    launches = [entry["arguments"] for entry in log() if entry["command"] == "launch"]
    assert launches[0] == launches[1]
    assert [entry["arguments"]["breakpoints"] for entry in log() if entry["command"] == "setBreakpoints"] == [[{"line": 2}]] * 2
    assert core.debugger.watches == ["x"]
    assert core.breakpoints.lines("a.py") == [1]


def test_restart_uses_the_adapters_request_when_it_has_one(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsRestartRequest")
    core = _core(tmp_path)
    _debug(core, tmp_path)
    stops = core.debugger.state.stop

    core.commands.run("debug.restart")

    _wait(lambda: _status(core) == "paused" and core.debugger.state.stop > stops)
    assert _commands(log).count("restart") == 1
    assert _commands(log).count("initialize") == 1


def test_restart_starts_the_last_configuration_again_after_it_ended(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.commands.run("debug.continue")
    _wait(lambda: _status(core) == "ended")

    core.commands.run("debug.restart")

    _wait(lambda: _status(core) == "paused")
    assert _commands(log).count("initialize") == 2


def test_restart_with_nothing_started_says_so(tmp_path):
    core = _core(tmp_path)

    assert core.commands.run("debug.restart") == "Nothing to restart"


def test_run_to_cursor_stops_at_the_caret_line_of_the_current_editor(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_RUN_TO_BREAKS", "1")
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.current_line = lambda: ("a.py", 5)

    assert core.commands.run("debug.run_to_cursor") is None

    _wait(lambda: _status(core) == "paused" and core.debugger.state.text.startswith("Paused at a.py:6"))
    _wait(lambda: [e["arguments"]["breakpoints"] for e in log() if e["command"] == "setBreakpoints"][-1] == [{"line": 2}])
    assert core.breakpoints.lines("a.py") == [1]


def test_run_to_cursor_when_not_paused_says_so(tmp_path):
    core = _core(tmp_path)
    core.current_line = lambda: ("a.py", 5)

    assert core.commands.run("debug.run_to_cursor") == "Not paused"


def test_run_to_cursor_without_a_shown_file_says_so(tmp_path, log):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    core.current_line = lambda: None

    assert core.commands.run("debug.run_to_cursor") == "Open a file first"


def test_a_program_exiting_with_a_code_ends_the_output_in_the_error_tone(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_EXIT_CODE", "3")
    core = _core(tmp_path)
    events = []
    core.output.observe(events.append)
    _debug(core, tmp_path)

    core.commands.run("debug.continue")

    _wait(lambda: any(event.kind == "finish" for event in events))
    [finish] = [event for event in events if event.kind == "finish"]
    assert (finish.summary, finish.tone) == ("Debug ended (code 3)", "error")


def test_a_program_exiting_cleanly_ends_the_output_in_the_muted_tone(tmp_path, log):
    core = _core(tmp_path)
    events = []
    core.output.observe(events.append)
    _debug(core, tmp_path)

    core.commands.run("debug.continue")

    _wait(lambda: any(event.kind == "finish" for event in events))
    assert [event.tone for event in events if event.kind == "finish"] == ["muted"]


def test_restart_answers_nothing_when_it_restarts(tmp_path, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsRestartRequest")
    core = _core(tmp_path)
    _debug(core, tmp_path)

    assert core.commands.run("debug.restart") is None


def test_restarting_a_target_builds_it_again(tmp_path, log):
    build = tmp_path / "builddir"
    build.mkdir()
    (build / "hello").write_text("", encoding="utf-8")
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    calls = []
    _meson(core, build, calls=calls)
    assert core.commands.run("debug.target", target="hello") is None
    _paused(core)

    assert core.commands.run("debug.restart") is None

    _wait(lambda: _commands(log).count("initialize") == 2 and _status(core) == "paused")
    assert calls == ["hello", "hello"]


def test_restarting_while_a_target_builds_is_refused(tmp_path, log):
    build = tmp_path / "builddir"
    build.mkdir()
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    model = BuildModel(build, targets=(Target("hello", "executable", "id1", ("hello",)),))
    building, release = threading.Event(), threading.Event()

    def build_target(target):
        building.set()
        release.wait(10)
        return RunResult("meson compile", 1, False, 0.1)

    core.commands.command("meson.model")(lambda: model)
    core.commands.command("meson.build_target")(build_target)
    worker = threading.Thread(target=core.commands.run, args=("debug.target",), kwargs={"target": "hello"})
    worker.start()
    try:
        assert building.wait(10)

        assert core.commands.run("debug.restart") == "A build is running: not restarting"
    finally:
        release.set()
        worker.join(10)


def test_the_state_says_where_the_program_is_and_what_its_variables_hold(tmp_path, log):
    core = _core(tmp_path)
    assert core.commands.run("debug.state")["status"] == "idle"
    _debug(core, tmp_path)

    state = core.commands.run("debug.state", wait=5)

    assert state["status"] == "paused" and state["stack"][0].startswith("a.py:2 ")
    [locals_] = state["variables"].values()
    assert set(locals_) == {"x", "point"}
    assert state["breakpoints"] == ["a.py:2"] and state["waits"] == []


def test_the_state_says_a_deadlock(tmp_path, log, monkeypatch):
    core = _core(tmp_path)
    _debug(core, tmp_path)
    assert core.commands.run("debug.state", wait=5)["status"] == "paused"
    found = Future()
    found.set_result((Wait(1, "lock", "journal", 1),))
    monkeypatch.setattr(core.debugger, "waits", lambda: found)
    [deadlock, wait] = core.commands.run("debug.state")["waits"]
    assert deadlock.startswith("Deadlock: ") and deadlock.endswith("waits for journal, which it has itself") and "journal" in wait
    broken = Future()
    broken.set_exception(RuntimeError("the program has ended"))
    monkeypatch.setattr(core.debugger, "waits", lambda: broken)
    assert core.commands.run("debug.state")["waits"] == ["not known: the program has ended"]


def test_a_file_and_a_target_are_debugged_with_the_options_kept_for_them(tmp_path, log):
    build = tmp_path / "builddir"
    build.mkdir()
    (build / "hello").write_text("", encoding="utf-8")
    core = _core(tmp_path, "cpp", {"request": "launch", "program": "{exe}", "cwd": "{build}"})
    _meson(core, build, calls=[])
    core.commands.run("run.set_options", program="target:hello", arguments="--n 'a b'", variables="MODE=x", folder=".")
    core.commands.run("debug.target", target="hello")
    _paused(core)
    launch = next(each["arguments"] for each in log() if each["command"] == "launch")
    assert launch == {
        "program": str(build / "hello"), "cwd": str(core.workspace.root), "args": ["--n", "a b"], "env": {**COLOUR_ENV, "MODE": "x"},
    }


@pytest.fixture
def program(tmp_path, monkeypatch):
    monkeypatch.setattr(processes, "refusal", lambda: "")
    started = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=tmp_path)
    yield started
    started.kill()
    started.wait()


def _joining(root):
    core = _core(root)
    languages = core.languages._languages
    for index, each in enumerate(languages):
        if each.name == "python":
            languages[index] = dataclasses.replace(each, debuggers=[dataclasses.replace(each.debuggers[0], attach={"processId": "{pid}", "justMyCode": True})])
    return core


def test_a_program_that_runs_is_joined_and_left_running(tmp_path, log, program, monkeypatch):
    core = _joining(tmp_path)
    ended = []
    monkeypatch.setattr(DebugPlugin, "_stop_run", lambda _plugin: ended.append(True))  # the Run panel may run that program

    assert core.commands.run("debug.running", pid=program.pid) is None
    _paused(core)

    asked = [each for each in log() if each["command"] in ("attach", "launch")]
    assert [(each["command"], each["arguments"]) for each in asked] == [("attach", {"processId": program.pid, "justMyCode": True})]
    core.commands.run("debug.stop")
    left = next(each["arguments"] for each in log() if each["command"] == "disconnect")
    assert left == {"terminateDebuggee": False} and program.poll() is None and not ended


def test_what_cannot_be_joined_is_said(tmp_path, monkeypatch, program):
    core = _joining(tmp_path)
    assert "No program of yours" in core.commands.run("debug.running", pid=os.getpid())
    monkeypatch.setattr(processes, "refusal", lambda: "not here")
    assert core.commands.run("debug.running", pid=program.pid) == "not here"


def test_an_agent_joins_only_what_was_started_from_here_and_asks_each_time(tmp_path, log, program, as_agent):
    core = _joining(tmp_path)
    (info,) = [info for info in core.commands.list() if info.name == "debug.running"]
    assert info.mutating and info.always_asks is True
    assert "only the user can look into it" in as_agent(core, "debug.running", pid=os.getppid())
    assert as_agent(core, "debug.running", pid=program.pid) is None
    _paused(core)
    assert as_agent(core, "debug.state")["stack"]
    assert "debug.running does it, and asks the user" in as_agent(core, "debug.restart")


def test_an_agent_does_not_look_into_a_program_the_user_joined(tmp_path, log, program, as_agent, monkeypatch):
    core = _joining(tmp_path)
    monkeypatch.setattr(processes, "is_started_here", lambda _pid: False)
    core.commands.run("debug.running", pid=program.pid)
    monkeypatch.undo()  # what it was when it was joined counts, until another session begins
    _paused(core)
    assert set(as_agent(core, "debug.state")) == {"status", "text"} and "only they look into it" in as_agent(core, "debug.evaluate", expression="x")
    assert core.commands.run("debug.state")["stack"]
    core.commands.run("debug.stop")
    assert set(as_agent(core, "debug.state")) == {"status", "text"}


def test_a_program_is_joined_with_the_debugger_of_what_it_is(tmp_path):
    core = _core(tmp_path)
    assert language_of_running(core, processes.Running(1, ["/usr/bin/python3"], 0.0)).name == "python"
    assert language_of_running(core, processes.Running(1, ["./sensor"], 0.0)).name == "cpp"
    joined = {(each.name, tuple(each.attach)) for language in core.languages.all() for each in language.debuggers if each.name in ("gdb", "lldb-dap", "rust-gdb")}
    assert joined == {("lldb-dap", ("pid",))} | (set() if sys.platform == "darwin" else {("gdb", ("pid",)), ("rust-gdb", ("pid",))})


def test_a_crash_is_read_only_from_a_core_file_of_this_computer(tmp_path, as_agent):
    core = open_workspace(tmp_path)
    try:
        assert "trust this folder first" in core.commands.run("debug.crash", path="notes")
        Trust().trust(tmp_path)
        (tmp_path / "notes").write_text("text")
        assert core.commands.run("debug.crash", path="notes") == "notes is not the core file of a program"
        assert core.commands.run("debug.crash", path="//server/share/core") == "That file is on another computer"
        assert core.commands.run("debug.crash", path="none") == "none is not the core file of a program"
        for given in ({"path": str(tmp_path.parent / "core")}, {"path": "../core"}, {"pid": 2**31 - 2}):
            assert "only the user opens it" in as_agent(core, "debug.crash", **given)
    finally:
        core.close()
