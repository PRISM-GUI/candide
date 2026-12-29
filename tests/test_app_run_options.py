import importlib.util

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.run_options import RunOptions
from candide.core.trust import Trust

SAYS = "import os, sys\nprint('got', sys.argv[1:], os.environ.get('MODE'))\n"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text(SAYS)
    (tmp_path / "asks.py").write_text("name = input('Who? ')\nprint('hello', name)\nimport time; time.sleep(.3)  # long enough to profile\n")
    (tmp_path / "notes.txt").write_text("")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _choose(window, path, label):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: window.current_path == path, 20)
    window._post(lambda: window._run_chosen(label))


def _said(window):
    last = window.core.output.last("run")
    return list(last[1]) if last is not None else []


def test_the_form_keeps_how_a_file_runs_and_runs_it(window):
    _choose(window, "a.py", "Run Options\u2026")
    window.app.wait_until(lambda: window.ro_popup.open, 20)
    assert window.ro_program.value == "a.py" and window.ro_ready.value
    window.ro_arguments.value = '--name "ada'
    window.app.wait_until(lambda: not window.ro_ready.value, 20)
    assert window.ro_note.value == "A quote is not closed."
    window.ro_arguments.value = '--name "ada l"'
    window.ro_variables.value = "MODE=fast"
    window.app.wait_until(lambda: window.ro_note.value == "It is given: \u201c--name\u201d  \u201cada l\u201d", 20)
    window._post(window.ro_arguments.focus)
    window.app.press_keys(["Enter"])
    window.app.wait_until(lambda: "got ['--name', 'ada l'] fast" in _said(window), 30)
    assert not window.ro_popup.open
    _choose(window, "a.py", "Run Options\u2026")
    window.app.wait_until(lambda: window.ro_popup.open, 20)
    assert (window.ro_arguments.value, window.ro_variables.value) == ('--name "ada l"', "MODE=fast")
    assert not window.ro_has_before.value
    window.ro_arguments.value = "{file}"
    window.ro_run.value += 1
    whole = window.core.workspace.root / "a.py"  # a path as this computer writes it, which the program is given
    window.app.wait_until(lambda: f"got [{str(whole)!r}] fast" in _said(window), 30)
    _choose(window, "a.py", "Run Options\u2026")
    window.app.wait_until(lambda: window.ro_popup.open and window.ro_has_before.value, 20)
    window.ro_before.value = '--name "ada l"   MODE=fast'
    window.app.wait_until(lambda: window.ro_arguments.value == '--name "ada l"', 20)


def test_a_file_that_does_not_run_has_no_form(window):
    _choose(window, "notes.txt", "Run Options\u2026")
    window.app.wait_until(lambda: window.status.value.startswith("Nothing here runs"), 20)
    assert not window.ro_popup.open


def test_the_options_follow_a_file_that_is_renamed(window):
    window.core.run_options.keep("a.py", RunOptions("x"))
    window._post(lambda: window._moves.follow("a.py", "b.py"))
    window.app.wait_until(lambda: window.core.run_options.programs() == ["b.py"], 20)


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
def test_a_program_that_asks_runs_in_the_terminal_and_again_in_the_same_tab(window):
    window.core.run_options.keep("asks.py", RunOptions(terminal=True))
    window._post(lambda: window._open("asks.py"))
    window.app.wait_until(lambda: window.current_path == "asks.py", 20)
    window._post(lambda: window._documents["asks.py"].replace((0, 0), (0, 0), "print('not saved yet')\n"))
    window.app.wait_until(lambda: "asks.py" in window._modified, 20)
    _choose(window, "asks.py", "Run File")
    side = window._terminals
    window.app.wait_until(lambda: window.tm_tabs.to_list() == ["asks.py"] and "Who?" in side.terminal("asks.py").text, 30)
    assert side.busy_names() == ["asks.py"]
    assert "not saved yet" in side.terminal("asks.py").text
    window._post(lambda: side.terminal("asks.py").send(b"ada\r"))
    window.app.wait_until(lambda: "hello ada" in side.terminal("asks.py").text and "[ended with code 0]" in side.terminal("asks.py").text, 20)
    window._post(lambda: window._run_chosen("Run Again"))
    window.app.wait_until(lambda: side.busy_names() == ["asks.py"] and "hello" not in side.terminal("asks.py").text, 20)
    assert window.tm_tabs.to_list() == ["asks.py"]
    window._post(lambda: side.terminal("asks.py").stop())


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
def test_a_program_that_asks_has_its_terminal_in_a_project_for_a_board_too(window):
    window.core.makers["python"] = lambda _path: None  # it is for this computer
    window.core.run_options.keep("asks.py", RunOptions(terminal=True))
    _choose(window, "asks.py", "Run File")
    side = window._terminals
    window.app.wait_until(lambda: window.tm_tabs.to_list() == ["asks.py"] and "Who?" in side.terminal("asks.py").text, 30)
    window._post(lambda: side.terminal("asks.py").stop())


def _profile_that_asks(window):
    window.core.run_options.keep("asks.py", RunOptions(terminal=True))
    done = window.core.builder.submit(window.core.commands.run, "run.profile_file", path="asks.py")
    side = window._terminals
    window.app.wait_until(lambda: window.tm_tabs.to_list() == ["asks.py"] and "Who?" in side.terminal("asks.py").text, 30)
    return done, side


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
def test_a_profiled_program_that_asks_is_answered_in_the_terminal(window):
    done, side = _profile_that_asks(window)
    window._post(lambda: side.terminal("asks.py").send(b"ada\r"))
    window.app.wait_until(done.done, 30)
    assert done.result().startswith("exited with code 0. Profiled: ") and "hello ada" in side.terminal("asks.py").text


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
@pytest.mark.parametrize("end", ["stop", "tab"])
def test_a_profiled_program_that_waits_for_an_answer_is_stopped(window, end):
    done, side = _profile_that_asks(window)
    if end == "stop":
        assert window.core.commands.run("run.stop") == "stopped"
    else:
        window._post(lambda: side._forget(side._shells["asks.py"]))
    window.app.wait_until(done.done, 30)
    assert done.result().startswith("stopped")
    window.app.wait_until(lambda: not side.busy_names(), 20)


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
@pytest.mark.skipif(importlib.util.find_spec("debugpy") is None, reason="debugpy is not installed")
def test_a_debugged_program_that_asks_is_answered_in_the_terminal(window):
    core, side = window.core, window._terminals
    core.run_options.keep("asks.py", RunOptions(terminal=True))
    core.breakpoints.toggle("asks.py", 1)
    window._post(lambda: window._open("asks.py"))
    window.app.wait_until(lambda: window.current_path == "asks.py", 20)
    window._post(window._debug.debug_file)
    window.app.wait_until(lambda: window.tm_tabs.to_list() == ["asks.py"] and "Who?" in side.terminal("asks.py").text, 60)
    window._post(lambda: side.terminal("asks.py").send(b"ada\r"))
    window.app.wait_until(lambda: core.debugger.state.status == "paused", 30)
    assert "Paused at asks.py:2" in core.debugger.state.text
    core.commands.run("debug.continue")
    window.app.wait_until(lambda: "hello ada" in side.terminal("asks.py").text and core.debugger.state.status == "ended", 30)
