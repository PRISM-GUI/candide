"""The Terminal panel in the window, on real shells."""

import re
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import shells
from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not prism.has_terminal, reason="needs sh, and a build of PRISM with terminals"
)


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(shells, "command", lambda *_chosen: ["/bin/sh"])
    monkeypatch.setenv("PS1", "$ ")
    monkeypatch.delenv("ENV", raising=False)
    # A shell that tells pastes from typing runs none of their lines, and nothing is asked.
    inputrc = tmp_path / "inputrc"
    inputrc.write_text("set enable-bracketed-paste off\n", encoding="utf-8")
    monkeypatch.setenv("INPUTRC", str(inputrc))
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n", encoding="utf-8")
    opened = build_window(open_workspace(tmp_path))
    yield opened
    opened.close()


def _tabs(window):
    return window.tm_tabs.to_list()


def _shell(window, name="sh"):
    return window._terminals.terminal(name)


def _type(window, text, name="sh"):
    window._post(lambda: _shell(window, name).send(text.encode() + b"\r"))


def _started(app, window, name="sh"):
    app.wait_until(lambda: name in _tabs(window) and "$" in _shell(window, name).text, 10)


def test_opening_a_folder_starts_no_shell_and_the_key_starts_one_there(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        assert _tabs(window) == []
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        _type(window, "pwd")
        app.wait_until(lambda: str(tmp_path.resolve()) in _shell(window).text.replace("\n", ""), 10)
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        app.wait_until(lambda: window.layout.auto_open == "", 5)
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        app.wait_until(lambda: window.layout.auto_open == "terminal", 5)
        assert _tabs(window) == ["sh"]  # the same shell, still running
        assert _shell(window).running


def test_a_second_shell_gets_its_own_name_and_can_be_renamed(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("New Terminal"))
        _started(app, window)
        window._post(lambda: window._menu_bar._view_chosen("New Terminal"))
        _started(app, window, "sh 2")
        assert window.tm_current.value == 1
        window._post(lambda: window._terminals.renamed("sh"))  # taken
        window._post(lambda: window._terminals.renamed("server"))
        app.wait_until(lambda: _tabs(window) == ["sh", "server"], 5)
        assert window.tm_current.value == 1 and _shell(window, "server").running


def test_exit_closes_the_tab(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        _type(window, "exit")
        app.wait_until(lambda: _tabs(window) == [], 10)


def test_closing_a_busy_shell_asks_and_an_idle_one_does_not(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        _type(window, "sleep 100")
        app.wait_until(lambda: _shell(window).busy, 10)
        window._post(lambda: window.tm_tabs.erase(0))  # the tab's own cross
        app.wait_until(lambda: window.tm_confirm.open, 5)
        assert _tabs(window) == ["sh"] and "still running" in window.tm_confirm_text.value
        window._post(lambda: window._terminals.answered(False))
        app.wait_until(lambda: not window.tm_confirm.open, 5)
        assert _shell(window).busy
        assert not window.reopen()  # it would end the program
        window._post(lambda: window.tm_tabs.erase(0))
        app.wait_until(lambda: window.tm_confirm.open, 5)
        window._post(lambda: window._terminals.answered(True))
        app.wait_until(lambda: _tabs(window) == [], 5)

        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        assert "sleep" not in _shell(window).text  # nothing left of the one before
        window._post(lambda: window.tm_tabs.erase(0))
        app.wait_until(lambda: _tabs(window) == [], 5)
        assert not window.tm_confirm.open


def test_restart_gives_a_fresh_shell_in_the_same_tab(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        _type(window, "mark=here; echo first")
        app.wait_until(lambda: "\nfirst" in _shell(window).text, 10)
        window._post(window._terminals.restart)
        app.wait_until(lambda: "first" not in _shell(window).text and "$" in _shell(window).text, 10)
        _type(window, "echo [$mark]")
        app.wait_until(lambda: "\n[]" in _shell(window).text, 10)
        assert _tabs(window) == ["sh"]


def test_a_file_name_opens_at_its_line_and_other_words_do_not(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        opened = []
        window._post(lambda: opened.append([window._terminals.link(word) for word in ("a.py:2:", "nothing", "https://a.org")]))
        app.wait_until(lambda: opened, 10)
        assert opened == [[True, False, False]] and window.current_path == "a.py"
        assert window._current_line() == ("a.py", 1)


def test_a_paste_of_several_lines_asks_and_a_clipboard_write_is_said(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        window._post(lambda: window._terminals.risky_paste("echo a\necho b\n"))
        app.wait_until(lambda: window.tm_confirm.open, 5)
        assert "echo a" in window.tm_confirm_text.value and "\nb" not in _shell(window).text
        window._post(lambda: window._terminals.answered(True))
        app.wait_until(lambda: re.search(r"^(\$ )?b$", _shell(window).text, re.MULTILINE), 10)  # dash: after its prompt
        _type(window, "printf '\\033]52;c;aGk=\\007'")
        app.wait_until(lambda: "clipboard" in window.status.value, 10)


def test_only_a_trusted_folders_environment_is_active(window, tmp_path):
    programs = tmp_path / ".venv" / "bin"
    programs.mkdir(parents=True)
    (tmp_path / ".venv" / "pyvenv.cfg").touch()
    (programs / "python").touch()
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        _type(window, "echo [$VIRTUAL_ENV]")
        app.wait_until(lambda: "\n[]" in _shell(window).text, 10)
        Trust().trust(tmp_path)
        window._post(window._terminals.restart)
        app.wait_until(lambda: "[]" not in _shell(window).text and "$" in _shell(window).text, 10)
        _type(window, "echo [$VIRTUAL_ENV]")
        app.wait_until(lambda: "\n[/" in _shell(window).text, 10)


def test_an_agent_must_ask_before_opening_a_shell(window):
    mutating = {info.name for info in window.core.commands.list() if info.mutating}
    assert {"window.terminal", "window.new_terminal"} <= mutating


def test_no_command_types_in_a_terminal(window):
    names = {info.name for info in window.core.commands.list() if "terminal" in info.name}
    assert names == {"window.terminal", "window.new_terminal", "window.terminal_text"}


@pytest.mark.parametrize("trusted", [True, False])
def test_a_panel_left_open_has_a_shell_again_in_a_folder_one_trusts(window, tmp_path, trusted):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._menu_bar._view_chosen("Terminal"))
        _started(app, window)
        window._post(window._kept_layout.save_layout)
        window._post(lambda: setattr(window.status, "value", "saved"))
        app.wait_until(lambda: window.status.value == "saved", 5)
    window.close()
    if trusted:
        Trust().trust(tmp_path)
    again = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(again, timeout=60) as app:
            if trusted:
                _started(app, again)
            again._post(lambda: setattr(again.status, "value", "seen"))
            app.wait_until(lambda: again.status.value == "seen", 5)
            assert _tabs(again) == (["sh"] if trusted else [])
    finally:
        again.close()


@pytest.mark.parametrize("trusted", [True, False])
def test_a_click_on_the_panels_tab_opens_a_shell_ready_to_type_in_a_folder_one_trusts(window, tmp_path, trusted):
    if trusted:
        Trust().trust(tmp_path)
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: setattr(window.layout, "auto_open", "terminal"))
        app.wait_until(lambda: "terminal" in window.layout.shown, 5)
        if not trusted:
            app.wait_until(lambda: window._terminals._hint.shown.value, 5)
            assert _tabs(window) == []
            return
        _started(app, window)
        assert not window._terminals._hint.shown.value
        app.type_text("exit")
        app.wait_until(lambda: "exit" in _shell(window).text, 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: _tabs(window) == [] and window._terminals._hint.shown.value, 10)


def test_open_and_closed_terminals_follow_the_keys_the_user_chooses(window, monkeypatch):
    side = window._terminals
    with prism.headless(window, timeout=60) as app:
        for _ in range(2):
            window._post(lambda: window._menu_bar._view_chosen("New Terminal"))
            _started(app, window)
        window._post(lambda: window.tm_tabs.erase(0))
        app.wait_until(lambda: len(side._spare) == 1, 10)
        told = []
        chosen = window.core.settings.current.model_copy(update={"keys": {"window.terminal": "Ctrl+K"}})

        def choose() -> None:  # at once: the panel cannot be drawn with these stand-ins
            with monkeypatch.context() as patch:
                for shell in (*side._shells.values(), *side._spare):
                    patch.setattr(shell, "term", _Told(shell.term, told))
                window._apply_settings(chosen)

        window._post(choose)
        app.wait_until(lambda: len(told) == 2, 10)
    assert all("Ctrl+K" in keys for keys in told)


class _Told:
    """A terminal that notes the keys it is told to leave to the window."""

    def __init__(self, term, told: list) -> None:
        self._term, self._told = term, told

    def set_app_keys(self, keys: list[str]) -> None:
        self._told.append(keys)
        self._term.set_app_keys(keys)

    def __getattr__(self, name: str):
        return getattr(self._term, name)
