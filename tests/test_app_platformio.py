"""A PlatformIO project in the window: built with one press, its environment chosen from a list. pio is a fake one."""

import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from plugins.test_platformio import made, tools  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake pio is a script")


def test_a_project_is_built_and_its_environment_changed(tmp_path, tools):  # noqa: F811
    window = build_window(open_workspace(made(tmp_path)))
    try:
        with prism.headless(window, timeout=60) as app:
            there = window._menu_bar._there()
            assert {"builds", "board", "boards"} <= there and not {"build_folders", "tests", "flash", "sketch"} & there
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
