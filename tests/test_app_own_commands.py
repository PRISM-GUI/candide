"""Run > My Commands…, on real shells."""

import os

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.own_commands import OwnCommand
from candide.core.trust import Trust

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the lines are for sh")


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("print('hi')\n")
    (tmp_path / "doc").mkdir()
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _said(window):
    last = window.core.output.last("run")
    return list(last[1]) if last is not None else []


def _rows(window):
    return window.quick_results.to_list()


def test_a_first_command_is_asked_for_kept_and_run_then_picked_from_the_list(window):
    wait = window.app.wait_until
    window._post(lambda: window._run_chosen("My Commands\u2026"))
    wait(lambda: window.oc_popup.open, 20)
    assert not window.oc_ready.value
    window.oc_name.value, window.oc_line.value = "where", "echo one && pwd"
    wait(lambda: window.oc_ready.value, 20)
    window.oc_folder.value = "docs"
    wait(lambda: window.oc_note.value == "There is no folder docs" and not window.oc_ready.value, 20)
    window.oc_folder.value = "doc"
    wait(lambda: window.oc_ready.value, 20)
    window._post(window.oc_line.focus)
    window.app.press_keys(["Enter"])
    wait(lambda: f"{window.core.workspace.root}/doc" in _said(window) and "one" in _said(window), 30)
    assert not window.oc_popup.open

    window._post(lambda: window._run_chosen("My Commands\u2026"))
    wait(lambda: window.quick_open.open and _rows(window) == ["where \u2014 echo one && pwd", "New Command\u2026"], 20)
    before = window.core.output.last("run")
    window._post(window._quick.accept)
    wait(lambda: window.core.output.last("run") is not before and "one" in _said(window), 30)


def test_a_right_click_changes_or_removes_one_and_the_palette_has_them(window):
    wait, kept = window.app.wait_until, window.core.own_commands
    kept.keep("a", OwnCommand("echo a"))
    kept.keep("b", OwnCommand("echo b"))
    window._post(window._own_commands.choose)
    wait(lambda: len(_rows(window)) == 3, 20)
    window._post(lambda: (window._quick._right_clicked(), window._quick._menu_choice("Change\u2026")))
    wait(lambda: window.oc_popup.open and window.oc_line.value == "echo a", 20)
    window.oc_name.value = "b"
    wait(lambda: window.oc_note.value == "There is a command b already" and not window.oc_ready.value, 20)
    window.oc_name.value = "zebra"
    wait(lambda: window.oc_ready.value, 20)
    window.oc_save.value += 1
    wait(lambda: list(kept.all()) == ["zebra", "b"], 20)
    window._post(lambda: window._quick.show(">zebra"))
    wait(lambda: _rows(window)[:1] == ["My Command: zebra \u2014 echo a"], 20)
    window._post(lambda: window._own_commands.remove("zebra"))
    wait(lambda: list(kept.all()) == ["b"] and window.status.value == "Removed zebra: echo a", 20)


def test_the_projects_environment_is_active_and_nothing_runs_in_a_folder_not_trusted(window, tmp_path):
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("")
    for name in ("python", "mine"):
        (tmp_path / ".venv" / "bin" / name).write_text("#!/bin/sh\necho mine $VIRTUAL_ENV\n")
        (tmp_path / ".venv" / "bin" / name).chmod(0o755)
    core = window.core
    core.own_commands.keep("venv", OwnCommand("mine"))
    assert core.commands.run("run.own_commands") == {"venv": "mine"}
    assert core.commands.run("run.own", name="venv") == "exited with code 0"
    assert f"mine {tmp_path / '.venv'}" in _said(window)
    assert core.commands.run("run.again") == "exited with code 0"
    assert core.commands.run("run.own", name="other") == "There is no command other"
    Trust().distrust(tmp_path)
    assert core.commands.run("run.own", name="venv").endswith("trust this folder first")


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
def test_one_that_asks_runs_in_the_terminal(window):
    window.core.own_commands.keep("asks", OwnCommand("printf 'Who? '; read name; echo hello $name", terminal=True))
    window._post(lambda: window._own_commands.run("asks"))
    side = window._terminals
    window.app.wait_until(lambda: window.tm_tabs.to_list() == ["asks"] and "Who?" in side.terminal("asks").text, 30)
    window._post(lambda: side.terminal("asks").send(b"ada\r"))
    window.app.wait_until(lambda: "hello ada" in side.terminal("asks").text, 20)
