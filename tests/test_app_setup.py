"""The Set Up window and its offer, with made-up checks."""

import concurrent.futures
import os
import threading

import prism
import pytest

from candide.app import build_window
from candide.core import fpga_tools, setup
from candide.core.core import open_workspace
from candide.core.download import Release
from candide.core.refused import is_refused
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


def test_the_only_thing_missing_is_installed_from_the_offer_which_then_goes(window, found, monkeypatch):
    server = setup.Check("Verilog language server", "completion", needed=True, fix=setup.ServerInstall("verilog", "slang-server"))
    asked = []

    def install(language, server):
        asked.append((language, server))
        found[0] = setup.Check("Verilog language server", "completion", "slang-server", True)
        done = concurrent.futures.Future()
        done.set_result("verilog: slang-server")
        window._command_done("language.install_server", done)

    found[:] = [server]
    monkeypatch.setattr(window, "_install", install)
    with prism.headless(window, timeout=20) as app:
        window._post(window._setup.look)  # the first may have found the fixture's list
        app.wait_until(lambda: window.of_there.value and window.of_yes.text == "Install", 10)
        window.of_yes.value += 1
        app.wait_until(lambda: asked and not window.of_there.value and window.su_note.value == "Everything is there", 10)
        assert asked == [("verilog", "slang-server")] and not window.su_popup.open
        assert window.status.value == "The language server is installed"


def test_only_what_the_last_look_found_shows(window, found, monkeypatch):
    gates, looks = [threading.Event(), threading.Event()], []

    def look(*_a, **_k):
        there = list(found)
        looks.append(there)
        gates[len(looks) - 1].wait(20)
        return there

    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window.su_note.value == "2 missing", 10)  # the look it does by itself
        monkeypatch.setattr(setup, "checks", look)
        window._post(window._setup.look)
        app.wait_until(lambda: len(looks) == 1, 10)
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_popup.open, 10)
        found.pop()
        gates[0].set()
        app.wait_until(lambda: len(looks) == 2, 10)
        after = []
        window._post(lambda: after.append(window.su_note.value))
        app.wait_until(lambda: after, 10)
        assert after == ["Looking…"]
        gates[1].set()
        app.wait_until(lambda: window.su_note.value == "2 missing" and len(window.su_rows.to_list()) == 2, 10)


@pytest.mark.skipif(not prism.has_terminal, reason="built without a terminal")
def test_the_terminal_shows_the_command(window):
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: window._terminals.type("echo one-$((1 + 1))"))
        app.wait_until(lambda: window._terminals.in_front() is not None and "echo one-" in window._terminals.in_front().text, 10)
        assert "one-2" not in window._terminals.in_front().text


@pytest.mark.skipif(not prism.has_terminal, reason="built without a terminal")
def test_the_list_looks_again_when_the_command_has_ended(window, found, tmp_path, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/sh")
    # seconds of work in the shell this computer has: Windows' cmd and PowerShell have no sleep
    waiting = "sleep 1" if os.name != "nt" else "ping -n 3 127.0.0.1"
    found[0] = setup.Check("CMake", "Builds this project", needed=True, fix=setup.Typed(waiting))
    with prism.headless(window, timeout=40) as app:
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_popup.open and window.su_note.value == "2 missing", 10)
        window.su_rows.selected = 0
        app.wait_until(lambda: window._terminals.in_front() is not None and waiting in window._terminals.in_front().text, 10)
        found[0] = setup.Check("CMake", "Builds this project", "/usr/bin/cmake", True)
        assert window._setup.needed
        window._post(lambda: window._terminals.in_front().send(b"\r"))
        app.wait_until(lambda: not window._setup.needed and not window.of_there.value, 15)
        assert not window.su_popup.open


def test_an_offer_refused_is_asked_back(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value, 10)
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_popup.open, 5)
        assert not window.su_refused.value
        window.of_no.value += 1
        app.wait_until(lambda: not window.of_there.value, 5)
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_refused.value and window.su_note.value == "2 missing", 5)
        assert not window.of_there.value
        window.su_offers.value += 1
        app.wait_until(lambda: window.of_there.value and "CMake" in window.of_text.value, 5)
        assert not is_refused(tmp_path, "setup")


def test_an_agent_there_can_still_be_logged_in(window, found, monkeypatch):
    found[:] = [setup.Check("opencode", "An agent", "/bin/opencode", note="cannot tell whether it is logged in", then=setup.Typed("opencode auth login"))]
    typed = []
    monkeypatch.setattr(window._terminals, "type", typed.append)
    with prism.headless(window, timeout=20) as app:
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_note.value == "Everything is there", 10)
        assert window.su_rows.to_list() == ["✓  opencode – An agent, cannot tell whether it is logged in: click for the command"]
        window.su_rows.selected = 0
        app.wait_until(lambda: typed == ["opencode auth login"], 10)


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


def test_a_download_that_cannot_even_start_finishes_its_run(window, monkeypatch):
    def broken(*_args, **_more):
        raise OSError("no room left on the disk")

    monkeypatch.setattr(fpga_tools, "install", broken)
    release = Release("https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-24/oss-cad-suite-linux-x64-20261224.tgz", 10, "0" * 64)
    with prism.headless(window, timeout=20) as app:
        with pytest.raises(OSError):
            window._setup._suite._install(release)
        app.wait_until(lambda: window.core.output.running_on("build") == [], 5)


def test_a_debugger_is_installed_with_one_click(window, found, monkeypatch):
    found[:] = [setup.Check("Python debugger", "Debugs files", fix=setup.DebuggerInstall("python", "debugpy"))]
    asked = []
    monkeypatch.setattr(window, "_run_command", lambda name, worker, **args: asked.append((name, args)))
    with prism.headless(window, timeout=20) as app:
        window._post(window._setup.show)
        app.wait_until(lambda: window.su_note.value == "1 missing", 10)
        window.su_rows.selected = 0
        app.wait_until(lambda: asked == [("debug.install_adapter", {"language": "python", "adapter": "debugpy"})], 10)
