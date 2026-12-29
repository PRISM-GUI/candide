"""Expand Selection and Shrink Selection in the editor."""

import concurrent.futures

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.location import Position, Range
from candide.ui.menus import default_keys
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)
TEXT = 'é = f("two words", 1)\nb = 2\n'


class _Server:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def selection_ranges_async(self, path, places):
        self.asked.append((path, places))
        future = concurrent.futures.Future()
        if self.answers is not None:
            future.set_result(self.answers)
        return future

    def __getattr__(self, name):  # what the window asks by itself
        def nothing(*_args, **_kept):
            future = concurrent.futures.Future()
            future.set_result([])
            return future

        return nothing


@pytest.fixture
def opened(tmp_path, monkeypatch):
    windows = []

    def open_it(server=None, name="a.txt"):
        (tmp_path / name).write_text(TEXT, encoding="utf-8")
        core = open_workspace(tmp_path)
        if server is not None:
            monkeypatch.setitem(core.code_model._providers, "python", server)
        windows.append(build_window(core))
        return windows[-1]

    yield open_it
    for window in windows:
        window.close()


def _selected(window):
    document = window._documents[window._path]
    lines = document.text.split("\n")
    (first, start), (last, end) = document.selection
    assert first == last
    return lines[first].encode()[start:end].decode()


def _caret(window, app, name, *places):
    _on_logic_thread(window, app, lambda: window._open(name))
    app.wait_until(lambda: window.current_path == name, 20)
    selections = [(place, place) for place in places]
    _on_logic_thread(window, app, lambda: window._documents[name].set_selections(selections))
    app.wait_until(lambda: window._documents[name].selections == selections, 20)


def test_the_keys_grow_the_selection_and_go_back_the_same_way(opened):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _caret(window, app, "a.txt", (0, 9))  # in `two`, after a letter of two bytes
        steps = ["two", "two words", '"two words"', '"two words", 1', '("two words", 1)', 'é = f("two words", 1)']
        for step in steps:
            app.press_keys([default_keys()["edit.expand_selection"]])
            app.wait_until(lambda: _selected(window) == step, 20)
        for step in [*reversed(steps[:-1]), ""]:
            app.press_keys([default_keys()["edit.shrink_selection"]])
            app.wait_until(lambda: _selected(window) == step, 20)
        assert window._documents["a.txt"].caret == (0, 9)


def test_each_caret_grows(opened):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _caret(window, app, "a.txt", (0, 9), (1, 0))
        _on_logic_thread(window, app, window._grow.expand)
        app.wait_until(lambda: window._documents["a.txt"].selections == [((0, 8), (0, 11)), ((1, 0), (1, 1))], 20)


def test_the_servers_answer_goes_first(opened):
    server = _Server([[Range(Position(0, 4), Position(0, 6)), Range(Position(0, 0), Position(0, 21))]])
    window = opened(server, "a.py")
    with prism.headless(window, timeout=30) as app:
        _caret(window, app, "a.py", (0, 5))
        _on_logic_thread(window, app, lambda: (window._grow.expand(), window._grow.expand()))
        app.wait_until(lambda: _selected(window) == 'é = f("two words", 1)', 20)
        assert server.asked == [("a.py", [Position(0, 4)])]
        _on_logic_thread(window, app, window._grow.shrink)
        app.wait_until(lambda: _selected(window) == 'f(', 20)


def test_a_server_that_does_not_answer_is_not_waited_for(opened):
    window = opened(_Server(None), "a.py")
    with prism.headless(window, timeout=30) as app:
        _caret(window, app, "a.py", (0, 9))
        _on_logic_thread(window, app, window._grow.expand)
        app.wait_until(lambda: _selected(window) == "two", 20)


def test_a_selection_made_since_begins_anew(opened):
    window = opened()
    with prism.headless(window, timeout=30) as app:
        _caret(window, app, "a.txt", (0, 9))
        _on_logic_thread(window, app, window._grow.expand)
        app.wait_until(lambda: _selected(window) == "two", 20)
        _caret(window, app, "a.txt", (1, 0))
        _on_logic_thread(window, app, window._grow.shrink)
        assert window._documents["a.txt"].selections == [((1, 0), (1, 0))]
        _on_logic_thread(window, app, window._grow.expand)
        app.wait_until(lambda: _selected(window) == "b", 20)
