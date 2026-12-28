"""The window on a CMake project: the Build menu, the CMake panel and the Tests panel work as with Meson."""

import json
import shutil
import subprocess

import prism
import pytest
from conftest import menu_items

from candide.app import build_window
from candide.core.core import open_workspace
from candide.ui import targets_tree
from tests_helpers_cmake import make_project

pytestmark = pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")


def test_a_cmake_project_builds_and_tests_from_the_window(tmp_path):
    make_project(tmp_path)
    preset = {"name": "dev", "binaryDir": "${sourceDir}/build"}
    (tmp_path / "CMakePresets.json").write_text(json.dumps({"version": 6, "configurePresets": [preset]}))
    core = open_workspace(tmp_path)
    core.commands.run("cmake.setup", name="build")
    window = build_window(core)
    try:
        with prism.headless(window, timeout=60) as app:
            shown = window._menu_bar._shown
            assert "Preset\u2026" in [item["text"] for item in shown["build_menu"] if item != "-"]
            assert "CMake" in [item["text"] for item in menu_items(window, "view_menu")]
            app.press_keys(["Ctrl+B"])
            app.wait_until(lambda: window.status.value.startswith("Build: done"), 40)
            app.wait_until(lambda: "good" in window._tests._known(), 10)
            window._tests.run()
            app.wait_until(lambda: window._tests._known()["bad (1)"].result == "FAIL", 20)
            assert window._tests._known()["good"].result == "OK"
            assert (window._tests._known()["good"].path, window._tests._known()["good"].line) == ("CMakeLists.txt", 9)
            assert window._run_command("run.target", target="app").result(20) == "exited with code 0"
            assert window.setup_by_meson.value is False
    finally:
        window.close()


def test_what_a_project_downloads_is_listed_and_opens_where_it_is_declared(tmp_path):
    make_project(tmp_path)
    (tmp_path / "deps.cmake").write_text(
        "include(FetchContent)\n\nFetchContent_Declare(Catch2 URL https://example.org/c.zip VERSION 3)\n"
    )
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            rows = window.cmake_dependencies_source
            app.wait_until(lambda: rows.root_count() == 1, 10)
            assert rows.label(0) == "Catch2 3" and rows.note(0) == "not downloaded \u00b7 example.org/c.zip"
            window._post(lambda: rows.activate(0))
            app.wait_until(lambda: window._path == "deps.cmake", 10)
            document = window._documents["deps.cmake"]
            app.wait_until(lambda: document.caret[0] == 2, 5)
    finally:
        window.close()


def test_a_folder_made_outside_candide_says_why_it_shows_nothing_yet(tmp_path):
    make_project(tmp_path)
    subprocess.run(["cmake", "-S", ".", "-B", "out"], cwd=tmp_path, check=True, capture_output=True)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: "show after a build" in window.meson_folder.value, 10)
            app.press_keys(["Ctrl+B"])
            app.wait_until(lambda: "show after a build" not in window.meson_folder.value, 40)
            assert window.meson_options_source.row_count() > 0
    finally:
        window.close()


def test_what_a_target_uses_is_listed_and_leads_to_its_build_file(tmp_path, monkeypatch):
    make_project(tmp_path)
    core = open_workspace(tmp_path)
    core.commands.run("cmake.setup", name="build")
    window, asked = build_window(core), []
    try:
        with prism.headless(window, timeout=60) as app:
            source = window.meson_targets_source
            app.wait_until(lambda: any(target.name == "util" for target in source._targets.values()), 10)
            monkeypatch.setattr(window, "_choose", lambda rows, act, title, none: asked.append((rows, act)))
            util = next(node for node in map(source.root_at, range(source.root_count())) if source.label(node) == "util")
            window._post(lambda: setattr(window.meson_targets, "selected", util))
            app.wait_until(lambda: targets_tree.LINKS in (window._meson._targets_menu_items() or []), 10)
            window._post(lambda: window._meson._targets_menu_choice(targets_tree.LINKS))
            app.wait_until(lambda: asked, 20)
            assert "used by app" in asked[0][0]
            window._post(lambda: asked[0][1]("used by app"))
            app.wait_until(lambda: window.current_path == "CMakeLists.txt", 10)
            line = window._documents["CMakeLists.txt"].caret[0]
            assert "add_executable(app" in window._documents["CMakeLists.txt"].text.split("\n")[line]
    finally:
        window.close()


def test_the_form_begins_with_the_preset_that_brings_the_compiler(tmp_path):
    make_project(tmp_path)
    (tmp_path / "arm.cmake").touch()
    presets = [{"name": "plain", "binaryDir": "${sourceDir}/build"}, {"name": "board", "binaryDir": "${sourceDir}/out", "toolchainFile": "arm.cmake"}]
    (tmp_path / "CMakePresets.json").write_text(json.dumps({"version": 6, "configurePresets": presets}))
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._meson.show_setup(lambda: None))
            app.wait_until(lambda: window.setup_preset.value == "board" and not window.setup_by_hand.value, 10)
            assert window._meson.form._asked() == ("cmake.setup_preset", {"name": "board"})
    finally:
        window.close()
