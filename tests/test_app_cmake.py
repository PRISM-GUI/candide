"""The window on a CMake project: the Build menu, the CMake panel and the Tests panel work as with Meson."""

import json
import shutil

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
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
            assert "Configure Preset\u2026" in [item["text"] for item in shown["build_menu"] if item != "-"]
            assert "CMake" in [item["text"] for item in shown["view_menu"] if item != "-"]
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
