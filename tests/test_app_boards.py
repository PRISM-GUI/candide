"""The Build menu of a project with a board. Nothing is plugged in: the tools are fake ones."""

import concurrent.futures
import shutil
import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.plugins.meson_jobs import RunResult
from conftest import menu_items
from plugins.test_fpga_load import _asked, _write, project  # noqa: F401  (a fixture)
from plugins.test_mcu import make_application, tools, zephyr_base  # noqa: F401  (fixtures)


def _done(result) -> concurrent.futures.Future:
    done: concurrent.futures.Future = concurrent.futures.Future()
    done.set_result(result)
    return done


@pytest.fixture
def window(project):  # noqa: F811
    window = build_window(open_workspace(project))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def test_a_board_adds_its_two_items(window, project):  # noqa: F811
    assert "board" in window._menu_bar._there()
    _write(project, "")
    for told in list(window.core.workspace._observers):
        told({"fpga.toml"})
    assert "board" not in window._menu_bar._there()


def test_load_runs_at_once_and_the_flash_waits_for_a_yes(window, project):  # noqa: F811
    (project / "said_openFPGALoader_detect").write_text("model  LFE5U-12")
    window._post(lambda: window._build_chosen("Load into the Board"))
    window.app.wait_until(lambda: window.status.value.startswith("Load into the Board: done"), 20)
    asked = len(_asked(project))
    window._post(lambda: window._build_chosen("Write to Flash\u2026"))
    window.app.wait_until(lambda: window.tm_confirm.open, 20)
    assert "flash of the ULX3S" in window.tm_confirm_text.value
    assert len(_asked(project)) == asked
    window._post(lambda: window._terminals.answered(True))
    window.app.wait_until(lambda: window.status.value.startswith("Write to Flash: done"), 20)
    assert "-f" in (project / "asked").read_text().splitlines()[-1].split()


class FakeQuick:
    """The popup that picks among rows, which would wait for a click."""

    def __init__(self):
        self.rows: list = []
        self.title = ""

    def choose(self, rows, title="", menus=None):
        self.rows, self.title = list(rows), title

    def close(self):
        pass


@pytest.fixture
def zephyr_window(tmp_path, tools, zephyr_base):  # noqa: F811
    window = build_window(open_workspace(make_application(tmp_path / "blink")))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("cmake"), reason="the fake compilers are scripts, and CMake builds it")
def test_a_zephyr_project_chooses_its_board_before_anything_is_built(zephyr_window, monkeypatch):
    window = zephyr_window
    assert "zephyr" in window._menu_bar._there()
    assert "Build for a Board\u2026" in [item["text"] for item in menu_items(window, "build_menu")]
    window.app.wait_until(lambda: ("Zephyr", "choose a board to build it") in [(text, note) for text, note, _icon in window._start.project._shown], 20)
    quick = FakeQuick()
    monkeypatch.setattr(window, "_quick", quick)
    window._post(lambda: window._menu_bar._choose("build_menu", "Build for a Board\u2026"))
    window.app.wait_until(lambda: quick.title == "Build for which board?", 20)
    assert [label for label, _choose in quick.rows] == ["ESP32C3 DevKitM  esp32c3_devkitm", "nRF5340 DK  nrf5340dk", "Nucleo F446RE  nucleo_f446re"]

    asked = []
    monkeypatch.setattr(window, "_run_command", lambda name, /, worker=None, **given: asked.append((name, given)) or _done(RunResult(name, 0, False, 0.1)))
    window._post(lambda: quick.rows[2][1]())
    window.app.wait_until(lambda: asked[:1] == [("mcu.build_for", {"board": "nucleo_f446re"})], 5)
    quick.title = ""
    window._post(lambda: window._board.choose_board(lambda: asked.append("goes on")))
    window.app.wait_until(lambda: quick.title, 20)
    window._post(lambda: quick.rows[0][1]())
    window.app.wait_until(lambda: asked[-1:] == ["goes on"], 5)  # with what was asked before the board was
    quick.rows, quick.title = [], ""
    window._post(lambda: window._build_chosen("Build"))
    window.app.wait_until(lambda: quick.title == "Build for which board?", 20)  # building with no folder asks for a board

