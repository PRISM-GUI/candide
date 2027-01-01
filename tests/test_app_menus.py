"""Every item of the menus does something: chosen with the mouse, or by its keys."""

import pathlib

import prism
import pytest

import candide
from candide.app import build_window
from candide.core.core import open_workspace
from candide.ui import menus
from candide.ui.window_commands import window_action
from git_help import made
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _shown(window, app):
    _on_logic_thread(window, app, lambda: window._open("a.py"))
    app.wait_until(lambda: window.current_path == "a.py", 5)


def test_no_item_is_without_an_action():
    sources = pathlib.Path(candide.__file__).parent.rglob("*.py")
    code = "".join(path.read_text("utf-8") for path in sources if path.name != "menus.py").replace("\\u2026", "…")
    texts = {item.text.replace("&", ""): item.id for menu in menus.BAR.values() for item in menus.flat(menu)}
    assert not [text for text, id in texts.items() if window_action(id) is None and f'"{text}"' not in code and text not in menus.AGENT_TABS]


def test_an_item_is_done_by_its_keys(window):
    with prism.headless(window, timeout=20) as app:
        _shown(window, app)
        app.press_keys(["Ctrl+Alt+B"])
        app.wait_until(lambda: window.core.bookmarks.paths() == ["a.py"], 5)
        app.press_keys(["Alt+Z"])
        app.wait_until(lambda: window._wrapped, 5)


@pytest.mark.parametrize("menu, text, seen", [
    ("view_menu", "Zoom In", lambda window: window.core.settings.current.zoom != 100),
    ("go_menu", "Toggle Bookmark", lambda window: window.core.bookmarks.paths() == ["a.py"]),
    ("go_menu", "Go to File…", lambda window: window.quick_open.open),
])  # fmt: skip
def test_an_item_chosen_in_a_menu_is_done(window, menu, text, seen):
    with prism.headless(window, timeout=20) as app:
        _shown(window, app)
        _on_logic_thread(window, app, lambda: window._menu_bar._choose(menu, text))
        app.wait_until(lambda: seen(window), 5)


_BUTTONS_ONLY: set[str] = set()  # sources whose rows do nothing themselves
_NOT_THERE = {"gh_rows_source", "vs_rows_source", "vs_history_source"}  # their panels: no GitHub remote, no version control but git


def test_a_double_click_or_enter_reaches_the_rows_of_every_list(tmp_path):
    """A list's source knows what `activate` does; its tree has to be told to call it."""
    root = made(tmp_path / "project", a_py="x = 1\n")
    (root / "test_a.py").write_text("def test_a(): pass\n")
    window = build_window(open_workspace(root))

    def connected(source):
        name = source.removesuffix("_source")
        trees = [getattr(window, tree) for tree in (name, f"{name}_rows") if hasattr(window, tree)]
        return any(vars(tree).get("_prism_keepalive") for tree in trees)

    try:
        sources = {name for name in dir(window) if name.endswith("_source") and hasattr(getattr(window, name), "activate")}
        assert "git_rows_source" in sources
        assert {name for name in sources if not connected(name)} == _BUTTONS_ONLY | _NOT_THERE
    finally:
        window.close()
