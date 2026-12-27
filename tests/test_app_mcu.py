"""A microcontroller's project in the window: its menu item, its row on the Start tab. The tools are fake ones."""

import pathlib
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import chip_files
from candide.core.core import open_workspace
from plugins.test_mcu import made, tools  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake compilers are scripts")


@pytest.fixture
def window(tmp_path, tools):  # noqa: F811
    window = build_window(open_workspace(made(tmp_path, "nucleo_f446re")))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _rows(window):
    return [(text, note) for text, note, _icon in window._start.project._shown]


def test_one_press_builds_and_loads(window):
    there = window._menu_bar._there()
    assert "board" in there and "flash" not in there
    window.app.wait_until(lambda: ("Nucleo-F446RE", "build it, then Build > Load into the Board") in _rows(window), 20)
    window._post(lambda: window._build_chosen("Load into the Board"))
    window.app.wait_until(lambda: window.status.value.startswith("Load into the Board: done"), 60)
    assert "% of the flash used" in window.status.value
    assert "openocd" in (window.core.workspace.root / "asked").read_text()
    window.app.wait_until(lambda: window.bo_title.value == "Nucleo-F446RE" and "% of the flash used" in window.bo_note.value, 20)
    assert window.bo_loads.value and not window.bo_flashes.value
    window.app.wait_until(lambda: ("Nucleo-F446RE", "builds in build") in _rows(window), 20)


def test_the_debug_menu_debugs_on_the_board(window):
    assert "board_debug" in window._menu_bar._there()
    window._post(lambda: window._debug.chosen("Debug on the Board"))
    window.app.wait_until(lambda: window.core.debugger.state.status == "paused", 60)
    (window.core.workspace.root / "gdb_left").touch()
    window._post(lambda: window._debug.chosen("Stop"))
    window.app.wait_until(lambda: window.core.debugger.state.status == "ended", 20)


def test_the_names_of_the_registers_are_offered_with_the_debugger(window, monkeypatch):
    fetched = []
    monkeypatch.setattr(chip_files, "fetch", lambda chip, said: fetched.append(chip) or pathlib.Path("STM32F446.svd"))
    window._post(lambda: window._debug.chosen("Debug on the Board"))
    window.app.wait_until(lambda: window.of_there.value and "STM32F446.svd" in window.of_text.value, 60)
    assert window.of_text.value == "See the registers of the STM32F446RE by name while you debug: STM32F446.svd, 2 MB from cmsis-svd-data."
    window.app.wait_until(lambda: window.core.debugger.state.status == "paused", 60)
    window._post(window._offers._accept)
    window.app.wait_until(lambda: "STM32F446.svd is here" in window.status.value, 20)
    assert fetched == ["STM32F446RE"]
    (window.core.workspace.root / "gdb_left").touch()
    window._post(lambda: window._debug.chosen("Stop"))
    window.app.wait_until(lambda: window.core.debugger.state.status == "ended", 20)
