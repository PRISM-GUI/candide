"""A PlatformIO project in the window: built with one press, its environment chosen from a list. pio is a fake one."""

import json
import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from plugins.test_platformio import REPORT, WRONG, made, made_with_tests, tools  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake pio is a script")


def test_a_project_is_built_and_its_environment_changed(tmp_path, tools):  # noqa: F811
    window = build_window(open_workspace(made(tmp_path)))
    try:
        with prism.headless(window, timeout=60) as app:
            there = window._menu_bar._there()
            assert {"builds", "board", "boards", "tests"} <= there and not {"build_folders", "flash", "sketch"} & there
            app.wait_until(lambda: any(text.startswith("uno") and "build it" in note for text, note, _icon in window._start.project._shown), 20)
            window._post(lambda: window._build_chosen("Build"))
            app.wait_until(lambda: window.status.value.startswith("Build: "), 30)
            assert window.status.value.startswith("Build: done: flash 2.9% (924 of 32256 bytes)")
            window._post(lambda: window._build_chosen("Board\u2026"))
            app.wait_until(lambda: window.quick_open.open, 20)
            window._post(dict(window._quick.choices)["atmelavr, nano  nano"])
            app.wait_until(lambda: window.bo_title.value.startswith("nano"), 20)
    finally:
        window.close()


def test_its_tests_run_from_the_tests_panel_and_the_failed_one_opens_at_its_check(tmp_path, tools):  # noqa: F811
    (tools / "report.json").write_text(json.dumps(REPORT))
    root = made_with_tests(tmp_path)
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(window._tests.run)
            app.wait_until(lambda: WRONG in (found := window._tests._tests_of("build")) and found[WRONG].failed_at, 30)
            window._post(lambda: window._tests._open(window._tests._tests_of("build")[WRONG]))
            app.wait_until(lambda: window.current_path == "test/test_sum/test_main.cpp" and window._documents[window.current_path].caret[0] == 7, 10)
    finally:
        window.close()
