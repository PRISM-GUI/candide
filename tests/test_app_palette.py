"""The palette and the lists to pick from: found by the words the menus use, with a line that says what is asked."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from git_help import made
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


def test_the_git_panes_actions_are_in_the_palette_in_its_words(tmp_path):
    window = build_window(open_workspace(made(tmp_path / "project", a_py="x = 1\n")))
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: window.git_branch.value, 10)
            assert _palette(window, app, "push")[0] == "Git: Push" and _palette(window, app, "stash") == ["Git: Set changes aside…"]
            assert "Git: Amend the last commit" in _palette(window, app, "commit")
            assert not [row for row in _palette(window, app, "") if row.startswith("git.")]
            _on_logic_thread(window, app, lambda: setattr(window.git_more, "items", ["Take back: a merge", "-", *window.git_more.items]))
            assert _palette(window, app, "merge")[0] == "Git: Take back: a merge"
            assert {row.partition("  ")[0] for row in _palette(window, app, "review") if row.startswith("Git: Review")} == {"Git: Review Branch", "Git: Review Uncommitted Changes"}  # once: the menu's
            _on_logic_thread(window, app, lambda: window._quick.show(">commit"))
            assert window.quick_results.to_list()[0] == "Git: Commit…"
            _on_logic_thread(window, app, window._quick.accept)
            app.wait_until(lambda: window.layout.auto_open == "git", 5)
            app.type_text("a message")
            app.wait_until(lambda: window.git_message.value == "a message", 5)
    finally:
        window.close()
