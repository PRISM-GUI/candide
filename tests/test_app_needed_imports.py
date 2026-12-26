"""A name taken from the completions brings its import with it."""

import concurrent.futures

import prism
import pytest

from candide.core import notebook as nb
from candide.core.code_model import Completion, TextEdit
from candide.core.location import Position, Range
from tests.test_app import _FakeServer, _window_with_server
from tests.test_app_notebooks import Shown


def _above(path, line, text):
    return TextEdit(path, Range(Position(line, 0), Position(line, 0)), text)


SQRT = Completion("sqrt", "sqrt(${1:x})", "Auto-import math", True, edits=(_above("a.py", 1, "from math import sqrt\n"),))
HELPER = Completion("helper", "", "./b", asked_later="item")


class _Server(_FakeServer):
    def __init__(self, *offered):
        super().__init__()
        self._offered = list(offered)
        self.asked, self.edits = [], concurrent.futures.Future()

    def completions_async(self, loc):
        return self._pool.submit(lambda: self._offered)

    def completion_edits_async(self, path, completion):
        self.asked.append((path, completion.asked_later))
        return self.edits


@pytest.fixture
def typed(tmp_path, monkeypatch):
    """The window with `text` open, once its last word was completed."""
    opened = []

    def type_in(server, text):
        window = _window_with_server(tmp_path, monkeypatch, server, {"a.py": text})
        running = prism.headless(window, timeout=20)
        opened.append((running, window))
        app = running.__enter__()
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        document = window._documents["a.py"]
        lines = text.split("\n")
        window._post(lambda: (document.set_caret(len(lines) - 1, len(lines[-1])), document.focus()))
        app.wait_until(lambda: document.caret == (len(lines) - 1, len(lines[-1])), 5)
        app.press_keys(["Ctrl+Space"])
        app.wait_until(lambda: window._lsp._shown, 5)
        app.press_keys(["Enter"])
        return app, window, document

    yield type_in
    for running, window in opened:
        running.__exit__(None, None, None)
        window.close()


def test_the_import_comes_with_the_name_and_goes_with_it(typed):
    app, _window, document = typed(_Server(SQRT), "import os\n\nx = sq")
    app.wait_until(lambda: document.text == "import os\nfrom math import sqrt\n\nx = sqrt(x)", 5)
    app.type_text("2")
    app.wait_until(lambda: document.text.endswith("x = sqrt(2)"), 5)
    document.undo()
    document.undo()
    assert document.text == "import os\n\nx = sq"


def test_one_the_server_tells_when_asked_comes_after(typed):
    server = _Server(HELPER)
    app, window, document = typed(server, "import os\n\nx = hel")
    app.wait_until(lambda: document.text.endswith("x = helper") and server.asked, 5)
    assert server.asked == [("a.py", "item")]
    app.type_text(".a")
    app.wait_until(lambda: document.text.endswith(".a"), 5)
    server.edits.set_result([_above("a.py", 0, "import helper\n")])
    app.wait_until(lambda: document.text == "import helper\nimport os\n\nx = helper.a", 5)
    assert document.caret == (3, 12)


def test_it_is_not_put_into_a_text_that_changed_above(typed):
    server = _Server(HELPER)
    app, window, document = typed(server, "import os\n\nx = hel")
    app.wait_until(lambda: server.asked, 5)
    window._post(lambda: document.replace((0, 0), (0, 9), "import sys"))
    app.wait_until(lambda: document.text.startswith("import sys"), 5)
    server.edits.set_result([_above("a.py", 1, "import helper\n")])
    app.wait_until(lambda: "helper was not added" in window.status.value, 5)
    assert document.text == "import sys\n\nx = helper"


def test_a_key_replaces_the_quotes_and_the_half_word_that_are_there(tmp_path, monkeypatch):
    text = 'é = {"a-key": 1}\né["a-k"]'
    key = Completion('"a-key"', replaces=Range(Position(1, 2), Position(1, 7)))
    window = _window_with_server(tmp_path, monkeypatch, _Server(key), {"a.py": text})
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        document = window._documents["a.py"]
        window._post(lambda: (document.set_caret(1, 7), document.focus()))
        app.wait_until(lambda: document.caret == (1, 7), 5)
        app.press_keys(["Ctrl+Space"])
        app.wait_until(lambda: window._lsp._shown, 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: document.text == text.replace("a-k\"]", "a-key\"]"), 5)
        assert document.caret == (1, 10)
    window.close()


def test_the_members_are_listed_after_a_dot(tmp_path, monkeypatch):
    window = _window_with_server(tmp_path, monkeypatch, _Server(Completion("path"), Completion("name")), {"a.py": "os"})
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        document = window._documents["a.py"]
        window._post(lambda: (document.set_caret(0, 2), document.focus()))
        app.wait_until(lambda: document.caret == (0, 2), 5)
        app.type_text(".")
        app.wait_until(lambda: window._lsp._shown, 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: document.text == "os.path", 5)
    window.close()


def test_what_the_name_picked_is_shows_beside_the_list(tmp_path, monkeypatch):
    server = _Server(Completion("path", about_later="item"), Completion("name", about="**The** name."))
    asked = []
    server.completion_about_async = lambda path, one: asked.append((path, one.label)) or server.edits
    window = _window_with_server(tmp_path, monkeypatch, server, {"a.py": "os."})
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        document = window._documents["a.py"]
        window._post(lambda: (document.set_caret(0, 3), document.focus()))
        app.wait_until(lambda: document.caret == (0, 3), 5)
        app.press_keys(["Ctrl+Space"])
        app.wait_until(lambda: asked == [("a.py", "path")], 5)
        server.edits.set_result("A module.")
        app.wait_until(lambda: "A module." in window._lsp._abouts._values.values(), 5)
        app.press_keys(["Down", "Enter"])
        app.wait_until(lambda: document.text == "os.name", 5)
    window.close()


def test_in_a_notebook_it_goes_to_the_cell_where_the_server_puts_it(tmp_path, monkeypatch):
    with Shown(tmp_path, ("code", "import os"), ("markdown", "text"), ("code", "x = sq")) as shown:
        sqrt = Completion("sqrt", "", "Auto-import math", edits=(_above("a.ipynb.cells.py", 0, "import math\n"),))
        answer = concurrent.futures.Future()
        answer.set_result([sqrt])
        monkeypatch.setattr(shown.window.core.code_model, "completions_async", lambda at: answer)
        code = shown.tab.in_order()[2].code
        shown.window._post(lambda: (code.set_caret(0, 6), code.focus()))
        shown.until(lambda: code.caret == (0, 6))
        shown.app.press_keys(["Ctrl+Space"])
        shown.until(lambda: shown.window._lsp._shown)
        shown.app.press_keys(["Enter"])
        shown.until(lambda: [nb.source_of(cell) for cell in shown.cells] == ["import math\nimport os", "text", "x = sqrt"])
