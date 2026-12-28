"""What an agent asks of the window: window.context, window.show_file, window.output."""

import threading

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _ran(app, window, name, **args):
    """The command's answer, run on another thread as the MCP server runs it."""
    future = window._runner.submit(window.core.commands.run, name, **args)
    app.wait_until(future.done, 10)
    return future.result()


def _select_line_two(app, document):
    document.set_caret(1, 0)
    app.wait_until(lambda: document.caret == (1, 0), 5)
    document.set_caret(1, 7, extend=True)


def test_the_context_is_the_shown_file_its_selection_and_the_unsaved_ones(window):
    with prism.headless(window, timeout=20) as app:
        assert _ran(app, window, "window.context") == {
            "file": "", "line": 0, "selected": "", "open_files": [], "unsaved": []
        }
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        document = window._documents["a.py"]
        window._post(lambda: document.replace((0, 0), (0, 3), "uno"))
        app.wait_until(lambda: "a.py" in window._modified, 5)
        _select_line_two(app, document)
        app.wait_until(lambda: document.selection != ((1, 0), (1, 0)), 5)

        assert _ran(app, window, "window.context") == {
            "file": "a.py", "line": 2, "selected": "two = 2", "open_files": ["a.py"], "unsaved": ["a.py"]
        }


def test_a_file_is_shown_at_its_line_and_none_outside_the_project(window, tmp_path_factory):
    outside = tmp_path_factory.mktemp("other") / "secret.py"
    outside.write_text("x\n")
    with prism.headless(window, timeout=20) as app:
        assert _ran(app, window, "window.show_file", path="b.py", line=3) == "shown"
        app.wait_until(lambda: window.current_path == "b.py", 5)
        app.wait_until(lambda: window._documents["b.py"].caret == (2, 0), 5)
        assert "no file" in _ran(app, window, "window.show_file", path=str(outside))
        assert "no file" in _ran(app, window, "window.show_file", path="gone.py")
        assert "no file" in _ran(app, window, "window.show_file", path="//host/share/b.py")
        assert window.current_path == "b.py"


def test_the_output_is_the_panels_last_lines(window):
    with prism.headless(window, timeout=20) as app:
        assert _ran(app, window, "window.output") == "empty"
        run = window.core.output.start("python a.py", channel="run")
        window.core.output.write(run, [f"line {n}" for n in range(300)])
        app.wait_until(lambda: "line 299" in window.run_lines.text, 5)

        assert _ran(app, window, "window.output", lines=2) == "line 298\nline 299"
        assert "no panel" in _ran(app, window, "window.output", panel="other")


def test_reading_the_terminal_asks_the_user(window):
    asks = {info.name: info.mutating for info in window.core.commands.list()}
    assert asks["window.terminal_text"]
    assert not asks["window.context"] and not asks["window.show_file"] and not asks["window.output"]


def test_a_file_closed_with_unsaved_edits_is_no_more_open(window):
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        window.open_file("b.py")
        app.wait_until(lambda: window.current_path == "b.py", 5)
        window._post(lambda: window._documents["b.py"].replace((0, 0), (0, 1), "w"))
        app.wait_until(lambda: "b.py" in window._modified, 5)
        window._post(lambda: window.open_files.erase(window.open_files.to_list().index("b.py")))
        app.wait_until(lambda: window.open_files.to_list() == ["a.py"], 5)

        assert _ran(app, window, "window.context")["open_files"] == ["a.py"]
        assert _ran(app, window, "window.context")["unsaved"] == ["b.py"]


def test_the_terminals_text_is_read_where_the_window_is(window, monkeypatch):
    seen = []

    class _Term:
        @property
        def text(self):
            seen.append(threading.current_thread())
            return "one\ntwo\n"

    with prism.headless(window, timeout=20) as app:
        monkeypatch.setattr(window._terminals, "in_front", lambda: _Term())
        here = []
        window._post(lambda: here.append(threading.current_thread()))
        app.wait_until(lambda: bool(here), 5)

        assert _ran(app, window, "window.terminal_text", lines=1) == "two"
        assert seen == [here[0]]
