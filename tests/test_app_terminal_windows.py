"""The Terminal panel on Windows, on a real cmd.exe; test_app_terminal.py has the rest, on sh."""

import sys

import prism
import pytest

from candide.app import build_window
from candide.core import shells
from candide.core.core import open_workspace

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not prism.has_terminal, reason="ConPTY")


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(shells, "command", lambda *_chosen: ["cmd", "/d", "/k", "prompt $$"])
    monkeypatch.setattr(shells, "name_of", lambda _shell: "cmd")
    opened = build_window(open_workspace(tmp_path))
    yield opened
    opened.close()


def _shell(window):
    return window._terminals.terminal("cmd")


def _type(window, text):
    window._post(lambda: _shell(window).send(text.encode() + b"\r"))


def _started(app, window):
    window._post(lambda: window._menu_bar._view_chosen("Terminal"))
    app.wait_until(lambda: window.tm_tabs.to_list() == ["cmd"] and "$" in _shell(window).text, 20)


def test_a_shell_starts_in_the_projects_folder_and_exit_closes_its_tab(window, tmp_path):
    with prism.headless(window, timeout=90) as app:
        _started(app, window)
        _type(window, "cd")
        app.wait_until(lambda: str(tmp_path) in _shell(window).text.replace("\n", ""), 20)
        assert not _shell(window).busy
        _type(window, "exit")
        app.wait_until(lambda: window.tm_tabs.to_list() == [], 20)


def test_closing_a_busy_shell_asks_and_ends_it(window):
    with prism.headless(window, timeout=90) as app:
        _started(app, window)
        _type(window, "ping -n 100 127.0.0.1")
        app.wait_until(lambda: _shell(window).busy, 20)
        window._post(lambda: window.tm_tabs.erase(0))
        app.wait_until(lambda: window.tm_confirm.open, 20)
        window._post(lambda: window._terminals.answered(True))
        app.wait_until(lambda: window.tm_tabs.to_list() == [], 20)


def test_ctrl_c_ends_a_program_and_not_its_shell(window):
    with prism.headless(window, timeout=90) as app:
        _started(app, window)
        _type(window, "ping -n 100 127.0.0.1")
        app.wait_until(lambda: _shell(window).busy and _shell(window).text.count("127.0.0.1") > 2, 20)  # it answers: before, it hears no Ctrl+C
        window._post(lambda: _shell(window).send(b"\x03"))
        app.wait_until(lambda: not _shell(window).busy, 20)
        assert _shell(window).running and window.tm_tabs.to_list() == ["cmd"]


def test_the_shell_of_this_machine_is_found_and_starts(tmp_path):
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=90) as app:
            window._post(lambda: window._menu_bar._view_chosen("Terminal"))
            app.wait_until(lambda: window.tm_tabs.to_list() != [], 20)
            (name,) = window.tm_tabs.to_list()
            assert name in ("pwsh", "powershell", "cmd")
            app.wait_until(lambda: tmp_path.name in window._terminals.terminal(name).text.replace("\n", ""), 60)
    finally:
        window.close()
