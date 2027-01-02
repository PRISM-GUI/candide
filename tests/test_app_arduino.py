"""An Arduino sketch in the window: built with one press, its board chosen from a list. arduino-cli is a fake one."""

import sys

import prism
import pytest

from conftest import remove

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
    assert window.bo_choice.value
    window._post(window._arduino.choose_board)
    _chosen(window, "Arduino Nano  ")
    app.wait_until(lambda: window.bo_title.value == "Arduino Nano", 20)


def test_a_sketch_is_coloured_as_cpp(window):
    language = window.core.languages.for_path("blink.ino")
    assert language.display == "Arduino" and language.highlight == "cpp"


def _chosen(window, start):
    acts = lambda: [act for label, act in window._quick.choices or [] if label.startswith(start)]  # noqa: E731
    window.app.wait_until(lambda: window.quick_open.open and acts(), 20)
    window._post(acts()[0])


def test_a_build_without_a_board_asks_for_it_then_builds(window):
    remove(window.core.workspace.root / "sketch.yaml")
    window._post(lambda: window._build_chosen("Build"))
    _chosen(window, "Arduino Nano  ")
    window.app.wait_until(lambda: window.status.value.startswith("Build: done"), 30)
    assert "arduino:avr:nano" in (window.core.workspace.root / "sketch.yaml").read_text()


def test_what_a_build_lacks_is_one_click_away(window, tools):  # noqa: F811
    app, sketch = window.app, window.core.workspace.root / "blink.ino"
    sketch.write_text("#include <DHT.h>\n" + sketch.read_text())
    (tools / "no_platform").touch()
    window._post(lambda: window._build_chosen("Build"))
    app.wait_until(lambda: "compiler for this board (arduino:avr) is not installed" in window.of_text.value, 30)
    window._post(window._offers._accept)
    app.wait_until(lambda: "DHT.h comes with the library DHT sensor library, by Adafruit" in window.of_text.value, 30)
    window._post(window._offers._accept)
    app.wait_until(lambda: window.status.value.startswith("Build: done"), 30)
    assert "DHT.h" not in window.of_text.value


def test_libraries_and_examples_are_picked_from_a_list(window, tools):  # noqa: F811
    app = window.app
    window._post(lambda: window._build_chosen("Arduino Library\u2026"))
    _chosen(window, "DHTNEW, by Rob")
    app.wait_until(lambda: (tools / "libraries").exists() and not window.status.value.endswith("\u2026"), 20)
    assert (tools / "libraries").read_text() == "DHTNEW\n"
    window._post(lambda: window._build_chosen("Arduino Examples\u2026"))
    _chosen(window, "DHTtester  ")
    app.wait_until(lambda: window.current_file.value.endswith("DHTtester.ino") and "An example of" in window.status.value, 20)
