"""The Build menu of a project with a board. Nothing is plugged in: the tools are fake ones."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from plugins.test_fpga_load import _asked, _write, project  # noqa: F401  (a fixture)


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
