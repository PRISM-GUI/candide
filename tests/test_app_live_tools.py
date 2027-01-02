"""The window while its project gets a build system: the panels, the menus and the tests come, and the folder is not opened again."""

import prism
import pytest

from candide.app import build_window
from candide.core.build_system import build_systems
from candide.core.commands import CALLER
from candide.core.core import open_workspace
from candide.core.trust import Trust
from conftest import menu_items, remove


@pytest.fixture
def window(tmp_path):
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _panels(window):
    return {name for name, _title, _build in window.core.panels.entries()}


def _items(window, menu):
    return [item["text"] for item in menu_items(window, menu)]


def test_a_folder_that_becomes_an_fpga_project_gets_its_tests_its_menus_and_its_board(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window._logic_thread is not None, 20)
        assert "tests" not in _panels(window) and "Simulate" not in _items(window, "run_menu")

        (tmp_path / "blinky.v").write_text("module blinky(input clk, output led);\nassign led = clk;\nendmodule\n")
        (tmp_path / "fpga.toml").write_text('board = "tangnano20k"\n')

        app.wait_until(lambda: "Simulate" in _items(window, "run_menu"), 30)
        app.wait_until(lambda: {"tests", "board", "build"} <= _panels(window), 30)
        assert window._tests is not None and "Board…" in " ".join(_items(window, "build_menu"))
        assert not window.reopening


def test_a_build_system_brings_its_panel_and_takes_it_away(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window._logic_thread is not None, 20)
        assert not {"meson", "cmake"} & _panels(window)

        (tmp_path / "meson.build").write_text("project('a', 'c')\n")
        app.wait_until(lambda: "meson" in _panels(window), 30)
        window._post(lambda: window._reveal_panel("meson"))
        app.wait_until(lambda: "meson" in window.layout.shown, 20)
        assert "New Build Folder\u2026" in window.meson_more.items

        remove(tmp_path / "meson.build")
        (tmp_path / "CMakeLists.txt").write_text("project(a C)\n")
        app.wait_until(lambda: "cmake" in _panels(window), 30)
        assert "meson" not in _panels(window) and "meson" not in window.layout.shown
        assert "Preset\u2026" in window.meson_more.items


def test_the_first_test_of_pytest_brings_the_tests_panel(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window._logic_thread is not None, 20)
        assert "tests" not in _panels(window)
        (tmp_path / "test_a.py").write_text("def test_a():\n    pass\n")
        app.wait_until(lambda: "tests" in _panels(window), 30)


def test_a_design_beside_cmake_has_its_menus_too(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window._logic_thread is not None, 20)
        (tmp_path / "CMakeLists.txt").write_text("project(firmware C)\n")
        (tmp_path / "fpga.toml").write_text('board = "tangnano20k"\n')
        app.wait_until(lambda: {"cmake", "board"} <= _panels(window), 30)
        app.wait_until(lambda: {"Simulate", "Run Target\u2026"} <= set(_items(window, "run_menu")), 30)
        assert build_systems(window.core) == ["cmake", "fpga"]


def test_the_panel_of_another_build_system_does_not_come_back_with_the_kept_layout(tmp_path):
    (tmp_path / "meson.build").write_text("project('a', 'c')\n")
    window = build_window(open_workspace(tmp_path))
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._reveal_panel("meson"))
        app.wait_until(lambda: "meson" in window.layout.shown, 20)
    window.close()
    remove(tmp_path / "meson.build")

    window = build_window(open_workspace(tmp_path))
    try:
        assert "meson" not in _panels(window) and "meson" not in window.layout.shown
    finally:
        window.close()


def test_an_agent_reads_what_a_window_command_did_or_why_not(window):
    def asked(name):
        caller = CALLER.set(1)
        try:
            return window.core.commands.run(name)
        finally:
            CALLER.reset(caller)

    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window._logic_thread is not None, 20)
        assert asked("window.simulate").startswith("Nothing to simulate: no file here")
        assert asked("window.prove").startswith("Nothing to prove: no file here")
        assert asked("window.chip") == asked("window.blocks") == "This is no FPGA project"
        assert not asked("window.waves").startswith("Asked")
        assert asked("window.settings").startswith("Asked of the user's window")
        assert window.core.commands.run("window.settings") is None
