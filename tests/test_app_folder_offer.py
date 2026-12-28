"""A folder of PlatformIO projects that is none itself: one line offers to open one of them."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.plugins.toolchain import ToolError
from candide.ui.folder_offer import projects_below

INI = "[env:uno]\nplatform = atmelavr\nboard = uno\nframework = arduino\n"


@pytest.fixture
def opened(tmp_path):
    windows = []

    def build(*files):
        for file in files:
            (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / file).write_text(INI)
        window = build_window(open_workspace(tmp_path))
        window._new_project.launch = lambda folder: window.launched.append(folder)
        window.launched = []
        windows.append(window)
        return window

    yield build
    for window in windows:
        window.close()


def _offer(window):
    return window._offers._waiting.get("folder")


def test_one_of_several_is_chosen_and_opened_in_its_own_window(opened, tmp_path):
    window = opened("blink/platformio.ini", "tests/mock/platformio.ini", "blink/.pio/libdeps/uno/Servo/platformio.ini")
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: _offer(window) is not None, 10)
        assert _offer(window).text == "This folder has 2 PlatformIO projects, each built from its own folder: which one do you open?"
        window._post(_offer(window).act)
        app.wait_until(lambda: window._quick.choices is not None, 10)
        assert [text for text, _act in window._quick.choices] == ["blink", "tests/mock"]
        window._post(lambda: window._quick.open_row(1))
        app.wait_until(lambda: window.launched == [tmp_path / "tests/mock"], 10)


def test_the_only_one_is_opened_at_once(opened, tmp_path):
    window = opened("firmware/platformio.ini")
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: _offer(window) is not None, 10)
        assert _offer(window).button == "Open firmware in its own window"
        window._post(_offer(window).act)
        app.wait_until(lambda: window.launched == [tmp_path / "firmware"], 10)


def test_a_project_of_its_own_is_not_asked(opened):
    window = opened("platformio.ini", "examples/a/platformio.ini")
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window._meson.system == "platformio", 10)
        assert _offer(window) is None


@pytest.mark.parametrize(("files", "folders"), [
    (["firmware/Makefile", "firmware/main.c", "docs/Makefile", "docs/a.c", "README.md"], ["firmware"]),
    (["b/Makefile", "b/top.v", "a/x/Makefile", "a/x/main.S", "tests/bench/Makefile", "tests/bench/a.c"], ["a/x", "b"]),
    (["blink/platformio.ini", "host/Makefile", "host/a.c"], ["blink"]),
    (["pyproject.toml", "ext/Makefile", "ext/a.c"], []),
    (["latex/Makefile", "latex/README.md", "Makefile", "a.c"], []),
])
def test_the_folders_that_are_built_from_themselves(files, folders):
    assert list(projects_below(files)) == folders


def test_the_only_folder_with_a_makefile_is_said(opened, tmp_path):
    window = opened("firmware/Makefile", "firmware/main.c")
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: _offer(window) is not None, 10)
        assert _offer(window).text == "firmware is built with make, from its own folder."


def test_a_command_that_lacks_a_program_offers_the_way_to_get_it(tmp_path):
    (tmp_path / "a.py").touch()
    window = build_window(open_workspace(tmp_path))

    def lacks():
        raise ToolError("the Pico SDK is not installed: File > Set Up Tools says how to get it")

    window.core.commands.command("tests.lacks")(lacks)
    window.core.commands.command("tests.fine")(lambda: "fine")
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._run_command("tests.lacks"))
            app.wait_until(lambda: window.of_text.value == "The Pico SDK is not installed." and window.of_there.value, 10)
            assert window.of_yes.text == "Set Up Tools\u2026"
            window.of_yes.value += 1
            app.wait_until(lambda: window.su_popup.open, 10)
            window._post(lambda: window._run_command("tests.lacks"))
            app.wait_until(lambda: "setup.lacking" in window._offers._waiting, 10)
            window._post(lambda: window._run_command("tests.fine"))
            app.wait_until(lambda: "setup.lacking" not in window._offers._waiting, 10)
    finally:
        window.close()
