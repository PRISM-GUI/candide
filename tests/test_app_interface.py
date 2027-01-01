"""Git > Interface Since a Release: a tag is chosen, and the tab says what breaks."""

import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.menus import GIT_MENU


def _git(root, *args):
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.h").write_text("void f(int a);\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "one")
    _git(tmp_path, "tag", "v1")
    (tmp_path / "a.h").write_text("\nvoid f(int a, int b);\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def test_a_release_is_chosen_and_the_tab_says_what_breaks(window):
    assert any(getattr(item, "id", "") == "window.interface_changes" for item in GIT_MENU)
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._menu_bar._choose("git_menu", "Interface Since a Release\u2026"))
        app.wait_until(lambda: window.quick_open.open, 10)
        window._post(lambda: window._quick.open_row(0))
        app.wait_until(lambda: window.current_file.value == "interface:v1", 10)
        page = window._file_pages._pages["interface:v1"]
        app.wait_until(lambda: "Since v1: 1 breaks the code of others (1 changed)" in page.document.text, 10)
        assert "b must be given too" in page.document.text
        window._post(lambda: window._follow_in_page("", "a.h#L2"))
        app.wait_until(lambda: window.current_path == "a.h" and window._documents["a.h"].caret[0] == 1, 10)
        window._documents["a.h"].set_text("")  # not saved
        window._post(lambda: window._menu_bar._choose("git_menu", "Interface Since a Release\u2026"))
        app.wait_until(lambda: window.quick_open.open, 10)
        window._post(lambda: window._quick.open_row(0))  # the same one again
        app.wait_until(lambda: "(1 removed)" in page.document.text, 10)  # read again
