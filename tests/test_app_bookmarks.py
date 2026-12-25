import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\nthree = 3\n")
    (tmp_path / "b.py").write_text("four = 4\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _caret(window, path, line):
    window._post(lambda: window._go_to_line(path, line))
    window.app.wait_until(lambda: window._current_line() == (path, line), 20)


def _run(window, command):
    window.core.commands.run(command)


def test_put_go_from_one_to_the_next_pick_and_take_off(window):
    def offered():
        items = window._menu_bar._shown["go_menu"]
        return next(item["enabled"] for item in items if item != "-" and item["text"].startswith("Next Bookmark"))

    assert not offered()
    _caret(window, "a.py", 1)
    _run(window, "window.toggle_bookmark")
    _caret(window, "b.py", 0)
    _run(window, "window.toggle_bookmark")
    window.app.wait_until(lambda: window.core.bookmarks.paths() == ["a.py", "b.py"] and offered(), 20)
    assert [mark[:2] for mark in window._documents["a.py"].gutter_marks()] == [(1, "bookmark")]

    _run(window, "window.next_bookmark")
    window.app.wait_until(lambda: window._current_line() == ("a.py", 1), 20)
    _run(window, "window.previous_bookmark")
    window.app.wait_until(lambda: window._current_line() == ("b.py", 0), 20)
    _run(window, "window.bookmarks")
    window.app.wait_until(lambda: window.quick_results.to_list() == ["a.py:2  two = 2", "b.py:1  four = 4"], 20)
    window._post(lambda: window._quick.open_row(0))
    window.app.wait_until(lambda: window._current_line() == ("a.py", 1), 20)

    window._post(lambda: window._documents["a.py"].replace((0, 0), (0, 0), "zero = 0\n"))
    window.app.wait_until(lambda: window.core.bookmarks.lines("a.py") == [2], 20)
    _caret(window, "a.py", 2)
    _run(window, "window.toggle_bookmark")
    window.app.wait_until(lambda: window.core.bookmarks.paths() == ["b.py"] and not window._documents["a.py"].gutter_marks(), 20)


def test_without_one_it_says_how_to_put_one(window):
    _run(window, "window.next_bookmark")
    window.app.wait_until(lambda: "Toggle Bookmark" in window.status.value, 20)
