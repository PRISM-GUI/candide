"""A project of STM32CubeIDE or Keil µVision in the window: one click writes its CMake files, and the project opens again, built with
them."""

import prism

from candide.app import build_window
from candide.core.core import open_workspace
from conftest import menu_items
from plugins.keil_help import write_project
from plugins.test_cube_projects import cube_files

ITEM = "Write CMake Files\u2026"


def test_the_offer_writes_the_files_and_the_project_is_built_with_them(tmp_path):
    window = build_window(open_workspace(cube_files(tmp_path)))
    window.may_reopen = True
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: "STM32CubeIDE" in window.of_text.value, 20)
            assert ITEM in [item["text"] for item in menu_items(window, "build_menu")]
            window.of_yes.value += 1
            app.wait_until(lambda: window._meson.system == "cmake", 30)
            assert not window.reopening
        assert (tmp_path / "CMakeLists.txt").is_file() and "CMakeLists.txt" in window.open_files.to_list()
    finally:
        window.close()


def test_the_offer_of_a_project_of_keil_writes_the_files_and_the_project_is_built_with_them(tmp_path):
    write_project(tmp_path)
    window = build_window(open_workspace(tmp_path))
    window.may_reopen = True
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: "Keil" in window.of_text.value, 20)
            assert ITEM in [item["text"] for item in menu_items(window, "build_menu")]
            window.of_yes.value += 1
            app.wait_until(lambda: window._meson.system == "cmake", 30)
            assert not window.reopening
        assert (tmp_path / "CMakeLists.txt").is_file() and "CMakeLists.txt" in window.open_files.to_list()
    finally:
        window.close()


def test_one_is_chosen_among_several(tmp_path):
    for folder in ("disco", "nucleo"):
        cube_files(tmp_path / folder)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(window._cube.choose)
            app.wait_until(lambda: window._quick.choices is not None, 20)
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: (tmp_path / "nucleo/CMakeLists.txt").is_file(), 20)
            app.wait_until(lambda: window._cube._folders == ["disco"], 20)
    finally:
        window.close()


def test_an_offer_that_failed_does_not_come_back_by_itself(tmp_path):
    root = cube_files(tmp_path)
    (root / ".project").write_text("no project at all")
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: "STM32CubeIDE" in window.of_text.value, 20)
            window.of_yes.value += 1
            app.wait_until(lambda: window._cube._failed, 20)
            window._post(window._cube.files_changed)
            app.wait_until(lambda: ".project" in window.status.value, 20)
            assert not (window.of_there.value and "STM32CubeIDE" in window.of_text.value)
            assert ITEM in [item["text"] for item in menu_items(window, "build_menu")]
    finally:
        window.close()


def test_an_agent_that_writes_the_files_asks_first(tmp_path):
    core = open_workspace(tmp_path)
    window = build_window(core)
    assert next(each for each in core.commands.list() if each.name == "window.write_cube_cmake").mutating
    window.close()
