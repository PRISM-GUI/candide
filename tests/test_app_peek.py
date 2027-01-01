"""Go > Show Definition Here, and Go > Last Edit."""

import prism
import pytest

from candide.core.code_model import Coloured
from tests.test_app import _TWO_FILES, _FakeServer, _span, _window_with_server


class _Server(_FakeServer):
    def __init__(self, place):
        super().__init__()
        self._place = place

    def definition_async(self, loc):
        return self._pool.submit(lambda: [self._place])


@pytest.fixture
def shown(tmp_path, monkeypatch):
    opened = []

    def show(server):
        window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
        opened.append(window)
        return window

    yield show
    for window in opened:
        window.close()


def _at(app, window, path, line, byte):
    window._post(lambda: window._open(path))
    app.wait_until(lambda: window.current_path == path, 10)
    window._post(lambda: window._documents[path].set_caret(line, byte))
    app.wait_until(lambda: window._documents[path].caret == (line, byte), 10)


def test_a_definition_is_read_over_the_file_and_gone_to(shown):
    window = shown(_Server(_span("b.py", 1, 2, 3)))
    with prism.headless(window, timeout=20) as app:
        _at(app, window, "a.py", 0, 4)
        app.press_keys(["Alt+F12"])
        app.wait_until(lambda: window.pk_popup.open, 10)
        assert window.pk_title.value == "f \u2014 b.py:2" and window.current_path == "a.py"
        assert window._peek._document.text == (window.core.workspace.root / "b.py").read_text()
        app.wait_until(lambda: sorted(window._peek._document.selection) == [(1, 3), (1, 4)], 10)
        app.press_keys(["Escape"])
        app.wait_until(lambda: not window.pk_popup.open, 10)
        window._post(lambda: window._go_chosen("Show Definition Here"))
        app.wait_until(lambda: window.pk_popup.open, 10)
        window.pk_go.value += 1
        app.wait_until(lambda: window.current_path == "b.py" and not window.pk_popup.open, 10)
        window._post(lambda: window._go_chosen("Back"))
        app.wait_until(lambda: window.current_path == "a.py", 10)


def test_the_names_of_what_is_shown_have_the_colours_of_the_server(shown, monkeypatch):
    server = _Server(_span("b.py", 1, 2, 3))
    asked = []
    monkeypatch.setattr(server, "colours_async", lambda path: asked.append(path) or server._pool.submit(lambda: [Coloured(0, (0, 1), "class")]))
    window = shown(server)
    with prism.headless(window, timeout=20) as app:
        _at(app, window, "a.py", 0, 4)
        laid = []
        monkeypatch.setattr(window._peek, "_document", _Seen(window._peek._document, laid))
        app.press_keys(["Alt+F12"])
        app.wait_until(lambda: laid, 10)
        assert laid == [[(0, 0, 1, "type")]] and "b.py" in asked


class _Seen:
    def __init__(self, document, laid):
        self._its, self._laid = document, laid

    def set_semantic_spans(self, spans):
        self._laid.append(spans)

    def __getattr__(self, name):
        return getattr(self._its, name)


def test_on_the_definition_there_is_nothing_to_show(shown):
    window = shown(_Server(_span("a.py", 0, 4, 5)))
    with prism.headless(window, timeout=20) as app:
        _at(app, window, "a.py", 0, 4)
        window._post(lambda: window._go_chosen("Show Definition Here"))
        app.wait_until(lambda: window.status.value == "This is the definition of f", 10)
        assert not window.pk_popup.open


def test_the_last_edit_is_gone_back_to(shown):
    window = shown(_Server(None))
    with prism.headless(window, timeout=20) as app:
        _at(app, window, "a.py", 0, 4)
        window._post(lambda: window._go_chosen("Last Edit"))
        app.wait_until(lambda: window.status.value == "Nothing was edited yet", 10)
        window._post(lambda: window._documents["a.py"].insert_snippet("xy"))
        app.wait_until(lambda: window._documents["a.py"].caret == (0, 6), 10)
        _at(app, window, "b.py", 1, 0)
        app.press_keys(["Ctrl+K", "Ctrl+Q"])
        app.wait_until(lambda: window.current_path == "a.py" and window._documents["a.py"].caret == (0, 6), 10)
        window._post(lambda: window._go_chosen("Back"))
        app.wait_until(lambda: window.current_path == "b.py", 10)
