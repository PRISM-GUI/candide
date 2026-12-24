"""The Set Up window and its offer, with made-up checks."""

import prism
import pytest

from candide.app import build_window
from candide.core import setup
from candide.core.core import open_workspace
from candide.core.trust import Trust


@pytest.fixture
def found(monkeypatch):
    checks = []
    monkeypatch.setattr(setup, "checks", lambda *_a, **_k: list(checks))
    return checks


@pytest.fixture
def window(tmp_path, found):
    Trust().trust(tmp_path)
    found[:] = [
        setup.Check("CMake", "Builds this project", needed=True, fix=setup.Typed("sudo dnf install cmake")),
        setup.Check("GitHub", "Pull requests", problem="gh is not logged in", fix=setup.Typed("gh auth login")),
        setup.Check("Git", "Changes", "/usr/bin/git"),
    ]
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def test_what_the_project_needs_is_offered_until_it_is_there(window, found):
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value, 10)
        assert window.of_text.value == "This project uses something that is not installed: CMake."
        window.of_yes.value += 1
        app.wait_until(lambda: window.su_popup.open and window.su_note.value == "2 missing", 10)
        assert window.su_rows.to_list() == [
            "✗  CMake: not installed, click for the command – Builds this project",
            "✗  GitHub: gh is not logged in, click for the command – Pull requests",
            "✓  Git – Changes",
        ]
        found[0] = setup.Check("CMake", "Builds this project", "/usr/bin/cmake", True)
        window.su_again.value += 1
        app.wait_until(lambda: window.su_note.value == "1 missing", 10)
        assert not window.of_there.value


def test_a_command_is_typed_and_not_run_and_what_is_there_does_nothing(window, monkeypatch):
    typed = []
    monkeypatch.setattr(window._terminals, "type", typed.append)
    with prism.headless(window, timeout=20) as app:
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_note.value == "2 missing", 10)
        window.su_rows.selected = 2
        window.su_rows.selected = 1
        app.wait_until(lambda: typed == ["gh auth login"], 10)
        assert not window.su_popup.open


@pytest.mark.skipif(not prism.has_terminal, reason="built without a terminal")
def test_the_terminal_shows_the_command(window):
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: window._terminals.type("echo one-$((1 + 1))"))
        app.wait_until(lambda: window._terminals.in_front() is not None and "echo one-" in window._terminals.in_front().text, 10)
        assert "one-2" not in window._terminals.in_front().text


def test_nothing_is_offered_in_a_folder_not_trusted(tmp_path, found):
    found[:] = [setup.Check("CMake", "Builds this project", needed=True)]
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: setattr(window.status, "value", "seen"))
            app.wait_until(lambda: window.status.value == "seen", 5)
            assert not window.of_there.value and window.su_note.value == ""
    finally:
        window.close()


def test_an_agent_can_ask_what_is_missing(window):
    assert window.core.commands.run("project.tools") == [
        {"tool": "CMake", "for": "Builds this project", "missing": "not installed", "needed": True, "get": "sudo dnf install cmake"},
        {"tool": "GitHub", "for": "Pull requests", "missing": "gh is not logged in", "needed": False, "get": "gh auth login"},
        {"tool": "Git", "for": "Changes", "found": "/usr/bin/git"},
    ]


def test_a_debugger_is_installed_with_one_click(window, found, monkeypatch):
    found[:] = [setup.Check("Python debugger", "Debugs files", fix=setup.DebuggerInstall("python", "debugpy"))]
    asked = []
    monkeypatch.setattr(window, "_run_command", lambda name, worker, **args: asked.append((name, args)))
    with prism.headless(window, timeout=20) as app:
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_note.value == "1 missing", 10)
        window.su_rows.selected = 0
        app.wait_until(lambda: asked == [("debug.install_adapter", {"language": "python", "adapter": "debugpy"})], 10)
