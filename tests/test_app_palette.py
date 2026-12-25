"""The palette and the lists to pick from: found by the words the menus use, with a line that says what is asked."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\n")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _palette(window, app, query):
    _on_logic_thread(window, app, lambda: window._quick.show(f">{query}"))
    return window.quick_results.to_list()


def test_the_palette_finds_a_menu_item_by_its_words_and_does_it(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        app.wait_until(lambda: window.current_path == "a.py", 5)
        assert _palette(window, app, "comment")[0] == "Edit: Toggle Comment  (Ctrl+/)"
        _on_logic_thread(window, app, window._quick.accept)
        app.wait_until(lambda: window.current_text == "# one = 1\n", 5)


def test_a_menu_item_that_cannot_be_used_now_is_not_offered(window):
    with prism.headless(window, timeout=20) as app:
        rows = _palette(window, app, "")
        assert "File: Settings…  (Ctrl+,)" in rows and "File: Save  (Ctrl+S)" in rows
        assert not [row for row in rows if "Toggle Comment" in row or "Command Palette" in row]


def test_a_command_a_menu_has_shows_once(window):
    with prism.headless(window, timeout=20) as app:
        rows = _palette(window, app, "")
        assert not [row for row in rows if row.startswith(("window.save", "window.settings", "tests.run "))]
        assert len(rows) == len(set(rows))


def test_the_popup_says_what_it_asks_and_when_nothing_matches(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, window._quick.show)
        assert "> actions" in window.quick_hint.value
        _on_logic_thread(window, app, lambda: window._quick.show("zzzz"))
        assert window.quick_hint.value == "Nothing matches"
        _on_logic_thread(window, app, lambda: window._choose(["alpha", "beta"], print, "Target to run"))
        assert window.quick_hint.value == "Target to run"


def test_a_list_with_nothing_in_it_does_not_open_and_says_why(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._choose([], print, "Target to run", none="There is no program to run"))
        assert not window.quick_open.open and window.status.value == "There is no program to run"
