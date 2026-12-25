"""An Arduino sketch in the window: built with one press, its board chosen from a list. arduino-cli is a fake one."""

import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from plugins.test_arduino import made, tools  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake arduino-cli is a script")


@pytest.fixture
def window(tmp_path, tools):  # noqa: F811
    window = build_window(open_workspace(made(tmp_path)))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def test_a_sketch_is_built_and_its_board_changed(window):
    app = window.app
    there = window._menu_bar._there()
    assert {"builds", "board", "boards"} <= there and not {"build_folders", "tests", "flash"} & there
    app.wait_until(lambda: any(text == "Arduino Uno" and "build it" in note for text, note, _icon in window._start.project._shown), 20)
    window._post(lambda: window._build_chosen("Build"))
    app.wait_until(lambda: window.status.value.startswith("Build: done: 5.0 % of the flash used"), 30)
    window._post(lambda: window._build_chosen("Board\u2026"))
    app.wait_until(lambda: window.quick_open.open, 20)
    rows = [label for label, _act in window._quick.choices]
    assert "Arduino Mega 2560  arduino:avr:mega" in rows
    window._post(dict(window._quick.choices)["Arduino Mega 2560  arduino:avr:mega"])
    app.wait_until(lambda: window.bo_title.value == "Arduino Mega 2560", 20)


def test_a_sketch_is_coloured_as_cpp_and_has_no_language_server(window):
    language = window.core.languages.for_path("blink.ino")
    assert language.display == "Arduino" and language.highlight == "cpp" and not language.servers
