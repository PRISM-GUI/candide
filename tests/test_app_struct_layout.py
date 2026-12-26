"""Show Structure Layout: said at the end of the lines, again after an edit, gone when asked once more."""

import prism
import pytest

from candide.app import build_window
from candide.core import struct_layout
from candide.core.core import open_workspace
from candide.core.struct_layout import Field, Layout, NoLayout
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)
TEXT = "struct S {\n    char a;\n    int b;\n};\nint x;\n"


def _layout(_model, _path, line, name=""):
    if line > 3 and not name:
        raise NoLayout("Put the caret in a struct or a class first")
    return Layout("S", 0, 8, 4, (Field("a", 1, 0, 8, 24, 1), Field("b", 2, 32, 32, 0, 4)))


@pytest.fixture
def window(tmp_path, monkeypatch):
    (tmp_path / "a.cpp").write_text(TEXT)
    monkeypatch.setattr(struct_layout, "layout_at", _layout)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def test_it_comes_follows_the_edits_and_goes(window, monkeypatch):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.cpp"))
        toggle = lambda: _on_logic_thread(window, app, lambda: window._go_chosen("Show Structure Layout"))
        toggle()
        app.wait_until(lambda: window.status.value == "S: 8 bytes, aligned on 4, 3 bytes unused", 5)
        asked = []
        monkeypatch.setattr(struct_layout, "layout_at", lambda _model, path, line, name="": asked.append((path, line, name)) or _layout(None, path, line, name))
        document = window._documents["a.cpp"]
        _on_logic_thread(window, app, lambda: document.replace((4, 0), (4, 0), "// "))
        app.wait_until(lambda: asked == [("a.cpp", 0, "S")], 5)
        toggle()
        app.wait_until(lambda: not window._layouts._shown, 5)


def test_elsewhere_it_says_what_to_do(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.cpp"))
        _on_logic_thread(window, app, lambda: window._documents["a.cpp"].set_caret(4, 0))
        _on_logic_thread(window, app, lambda: window._go_chosen("Show Structure Layout"))
        app.wait_until(lambda: window.status.value == "Put the caret in a struct or a class first", 5)
