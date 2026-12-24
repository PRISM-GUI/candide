"""Closing Candide's window: it asks when that would lose something."""

import sys
import threading

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.ui import terminal_window
from candide.ui.quit_window import question


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal_window, "shell_command", lambda: ["/bin/sh"])
    monkeypatch.setenv("PS1", "$ ")
    (tmp_path / "a.py").write_text("one = 1\n", encoding="utf-8")
    opened = build_window(open_workspace(tmp_path))
    prism.on_close_request(opened.may_close)
    yield opened
    prism.on_close_request(None)
    opened.close()


def _edit(app, window):
    window._post(lambda: window._open("a.py"))
    app.wait_until(lambda: window.current_path == "a.py", 10)
    window._post(lambda: window._documents["a.py"].set_text("two = 2\n"))
    app.wait_until(lambda: window.modified, 10)


def test_nothing_to_lose_closes_at_once(window):
    with prism.headless(window, timeout=30) as app:
        prism._simulate_close_request()
        with pytest.raises(RuntimeError, match="quit"):
            app.wait_until(lambda: False, 10)
    assert not window.qt_popup.open


def test_unsaved_edits_ask_and_save_all_keeps_them(window, tmp_path):
    with prism.headless(window, timeout=30) as app:
        _edit(app, window)
        prism._simulate_close_request()
        app.wait_until(lambda: window.qt_popup.open, 10)
        assert "a.py" in window.qt_text.value and window.qt_can_save.value
        assert (tmp_path / "a.py").read_text() == "one = 1\n"  # nothing done yet
        window._post(window._quitting.save_and_quit)
        with pytest.raises(RuntimeError, match="quit"):
            app.wait_until(lambda: False, 10)
    assert (tmp_path / "a.py").read_text() == "two = 2\n"


def test_a_file_that_cannot_be_saved_keeps_candide_open(window, monkeypatch):
    def refuse(_path):
        raise OSError("disk full")

    with prism.headless(window, timeout=30) as app:
        _edit(app, window)
        monkeypatch.setattr(window, "_write", refuse)
        prism._simulate_close_request()
        app.wait_until(lambda: window.qt_popup.open, 10)
        window._post(window._quitting.save_and_quit)
        app.wait_until(lambda: "disk full" in window.status.value, 10)
        assert app.is_running and window.modified


@pytest.mark.skipif(sys.platform == "win32" or not prism.has_terminal, reason="no terminal in this build of PRISM")
def test_a_busy_shell_asks_without_a_save_button(window):
    with prism.headless(window, timeout=30) as app:
        window._post(window._terminals.new)
        app.wait_until(lambda: "$" in window._terminals.terminal("sh").text if window.tm_tabs.to_list() else False, 10)
        window._post(lambda: window._terminals.terminal("sh").send(b"sleep 100\r"))
        app.wait_until(lambda: window._terminals.busy, 10)
        prism._simulate_close_request()
        app.wait_until(lambda: window.qt_popup.open, 10)
        assert "sh" in window.qt_text.value and not window.qt_can_save.value


def test_the_question_names_what_is_lost():
    assert question([], [], []) == ""
    assert question(["b.py", "a.py"], [], ["bash"]) == "Not saved:\na.py\nb.py\n\nStill running in a terminal:\nbash"
    assert question([str(i) for i in range(10)], [], []).endswith("\n7\nand 2 more")


def test_in_the_background_closing_says_the_agent_goes_on(tmp_path):
    stopped = []
    window = build_window(open_workspace(tmp_path))
    window.goes_on(lambda: stopped.append(1))
    try:
        assert not window.may_close() and window.qt_popup.open
        assert "goes on" in window.qt_text.value and window.qt_can_stop.value and not window.qt_can_save.value
        assert window.qt_quit.text == "Close the window"
        window._quitting.stop_project()
        assert stopped == [1]
    finally:
        window.close()


def test_a_project_asked_to_stop_can_be_saved_then_stopped(tmp_path):
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    stopped = []
    window = build_window(open_workspace(tmp_path))
    window.goes_on(lambda: stopped.append(1))
    try:
        window._open("a.txt")
        window._documents["a.txt"].set_text("two\n")
        window._modified.add("a.txt") if hasattr(window._modified, "add") else None
        assert not window._quitting.may_stop() and window.qt_save.text == "Save all and stop"
        window._quitting.save_and_quit()
        assert stopped == [1] and (tmp_path / "a.txt").read_text() == "two\n"
        window.may_close()
        assert window.qt_save.text == "Save all and close"
    finally:
        window.close()


def test_a_window_too_busy_to_say_what_it_loses_is_not_a_question(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.app._STOP_SECONDS", 0.2)
    window = build_window(open_workspace(tmp_path))
    window._modified.add("a.txt")
    go_on = threading.Event()
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: go_on.wait(10))
            with pytest.raises(RuntimeError, match="busy"):
                window.may_stop()
            go_on.set()
            done = []
            window._post(lambda: done.append(1))
            app.wait_until(lambda: done, 5)
            assert not window.qt_popup.open  # nobody waits for the answer now
    finally:
        go_on.set()
        window._modified.clear()
        window.close()
