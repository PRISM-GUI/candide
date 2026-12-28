"""The offer to get what the editor needs to know the names of the modules of a MicroPython board: one line above the files, for a
file the board runs, withdrawn once they are there."""

import prism
import pytest

from candide.app import build_window
from candide.core import serial_port, tools
from candide.core.board_names import stubs_folder
from candide.core.core import open_workspace

KEY = "board_names"
TEXT = "The editor can know the names of the board's modules, and complete them: a small free download"


def _stubs(folder):
    (folder / "stdlib").mkdir(parents=True, exist_ok=True)
    (folder / "machine.pyi").write_text("")
    (folder / "stdlib" / "VERSIONS").write_text("")


@pytest.fixture
def opened(tmp_path, monkeypatch):
    """A window on a project for a board, with the stubs of its board there when asked."""
    monkeypatch.setattr(serial_port, "ports", lambda: [])
    (tmp_path / "main.py").write_text("import machine\nprint('blink')\n")
    (tmp_path / "tool.py").write_text("import argparse\nprint(1)\n")
    windows = []

    def build(with_names=False):
        if with_names:
            _stubs(stubs_folder("rp2"))
        windows.append(build_window(open_workspace(tmp_path)))
        return windows[-1]

    yield build
    for window in windows:
        window.close()


def _offer(window):
    return window._offers._waiting.get(KEY)


def test_the_offer_comes_for_a_file_of_the_board_and_gets_them(opened, monkeypatch):
    window, asked = opened(), []
    monkeypatch.setattr(tools, "install_into", lambda folder, requirement: (asked.append((folder, requirement)), _stubs(folder)))
    with prism.headless(window, timeout=30) as app:
        assert _offer(window) is None
        window._post(lambda: window._open("main.py"))
        app.wait_until(lambda: window.current_path == "main.py" and _offer(window) is not None, 20)
        assert _offer(window).text == TEXT
        assert (_offer(window).button, _offer(window).refusal, _offer(window).first) == ("Get Them", "No, thanks", True)
        window.of_yes.value += 1
        app.wait_until(lambda: asked == [(stubs_folder("rp2"), "micropython-rp2-stubs")] and _offer(window) is None, 20)
        app.wait_until(lambda: window.core.board_names.stubs == stubs_folder("rp2"), 20)


def test_a_file_that_stays_on_this_computer_is_offered_nothing(opened):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._open("tool.py"))
        app.wait_until(lambda: window.current_path == "tool.py", 20)
        window._post(lambda: window.status.__setattr__("value", "seen"))
        app.wait_until(lambda: window.status.value == "seen", 20)
        assert _offer(window) is None


def test_the_names_that_are_there_are_not_offered(opened):
    window = opened(with_names=True)
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._open("main.py"))
        app.wait_until(lambda: window.current_path == "main.py", 20)
        window._post(lambda: window.status.__setattr__("value", "seen"))
        app.wait_until(lambda: window.status.value == "seen", 20)
        assert _offer(window) is None


def test_names_that_did_not_come_are_offered_again(opened, monkeypatch):
    def lost(_folder, _requirement):
        raise tools.InstallError("no network")

    window = opened()
    monkeypatch.setattr(tools, "install_into", lost)
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._open("main.py"))
        app.wait_until(lambda: window.current_path == "main.py" and _offer(window) is not None, 20)
        window.of_yes.value += 1
        app.wait_until(lambda: "no network" in window.status.value, 20)
        window._post(lambda: window._names_offer.look("main.py"))
        app.wait_until(lambda: _offer(window) is not None, 20)


def test_a_file_that_becomes_one_for_the_board_is_offered_them_then(opened):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._open("tool.py"))
        app.wait_until(lambda: window.current_path == "tool.py", 20)
        window._post(lambda: window._names_offer.look("tool.py"))
        window._post(lambda: window.core.documents.change("tool.py", "import machine\n"))
        window._post(lambda: (window.core.micropython._files_changed({"tool.py"}), window._names_offer.look("tool.py")))
        app.wait_until(lambda: _offer(window) is not None, 20)
