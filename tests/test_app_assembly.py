"""The Assembly tab in the window: what it shows, how the two sides follow each other, and typing."""

import json
import shutil
import threading
import time

import prism
import pytest

from candide.app import build_window
from candide.core.code_model import _answered
from candide.core.core import open_workspace
from candide.core.panels import in_one_group
from candide.core.trust import Trust
from candide.ui.assembly_tab import ASSEMBLY_KEY, _light
from candide.ui.context_menus import editor_items

SOURCE = """int total(int w, int n) {
    int s = 0;
    for (int i = 0; i < n; ++i)
        s += w / (i + 1);
    return s;
}

int twice(int x) {
    return x + x;
}
"""

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.cpp").write_text(SOURCE)
    entry = {"directory": str(tmp_path), "file": "a.cpp", "command": "g++ -O2 -o a.o -c a.cpp"}
    (tmp_path / "compile_commands.json").write_text(json.dumps([entry]))
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    core.code_model.document_symbols_async = lambda _path: _answered([])  # as without a language server
    window = build_window(core)
    yield window
    window.close()


def _show(app, window, line):
    window.open_file("a.cpp")
    app.wait_until(lambda: window.current_path == "a.cpp", 5)
    document = window._documents["a.cpp"]
    document.set_caret(line, 0)
    app.wait_until(lambda: document.caret[0] == line, 5)
    window._post(lambda: window._go_chosen("Show Assembly"))
    first = window._assembly._columns[0]
    app.wait_until(lambda: first.listing.text, 45)  # the first g++ on Windows takes 8 s, and more on a busy computer
    return document, first


def test_the_function_at_the_caret_opens_beside_the_code(window):
    with prism.headless(window, timeout=80) as app:
        _document, first = _show(app, window, 3)
        assert first.document.text.startswith("total(int, int):") and "twice" not in first.document.text
        assert first.note.value.startswith("g++ -O2 \u00b7 ") and first.note.value.partition("\n")[0].endswith("instructions")
        assert window.open_files.to_list() == ["a.cpp", ASSEMBLY_KEY] and window._tab_title(ASSEMBLY_KEY) == "Assembly"
        app.wait_until(lambda: window.layout.value["parts"], 5)
        assert not in_one_group(window.layout.value, "a.cpp", ASSEMBLY_KEY)
        assert window.current_path == "a.cpp"  # it keeps the keyboard
        window._post(lambda: window.open_files.erase(1))
        app.wait_until(lambda: window._assembly._path == "", 5)


def test_the_macros_and_the_optimizer_are_other_views_of_it(window):
    with prism.headless(window, timeout=40) as app:
        _document, first = _show(app, window, 3)
        window._assembly._view.value = "Macros replaced"
        app.wait_until(lambda: "int total(" in first.listing.text and "ret" in first.listing.text and "mov" not in first.listing.text, 20)
        assert first.note.value == "g++ -O2"
        window._assembly._view.value = "Optimizer"
        app.wait_until(lambda: "\u2713" in first.listing.text or "\u2717" in first.listing.text or "says nothing" in first.note.value, 20)
        window._assembly._view.value = "Assembly"
        app.wait_until(lambda: first.document.text.startswith("total(int, int):"), 20)


def test_selected_lines_show_the_function_that_holds_them(window):
    with prism.headless(window, timeout=40) as app:
        document, first = _show(app, window, 3)
        document.set_caret(8, 0)
        document.set_caret(8, 12, extend=True)
        app.wait_until(lambda: document.selection[0] != document.selection[1], 5)
        window._post(window._assembly.show)
        app.wait_until(lambda: first.listing.text.startswith("twice(int):"), 20)


def test_a_line_chosen_on_one_side_lights_the_other(window):
    with prism.headless(window, timeout=40) as app:
        document, first = _show(app, window, 3)
        file = str(window.core.workspace.root / "a.cpp")
        rows = first.listing.rows_of((file, 4))
        assert rows
        document.set_caret(2, 0)
        document.set_caret(3, 4)
        app.wait_until(lambda: list(first.document.lit_lines) == rows, 5)
        window._post(lambda: setattr(window.current_file, "value", ASSEMBLY_KEY))
        row, line = [(row, place[1]) for row, place in enumerate(first.listing.places) if place and place != (file, 4)][-1]
        first.document.set_caret(row, 0)
        app.wait_until(lambda: list(document.lit_lines) == [line - 1], 5)
        assert document.caret == (3, 4)


def test_what_is_lit_out_of_sight_is_scrolled_to():
    scrolled = []

    class Document:
        visible_lines = (0, 2)
        set_lit_lines = staticmethod(lambda _rows: None)
        scroll_to_line = staticmethod(scrolled.append)

    _light(Document, [1, 3])
    assert scrolled == []
    _light(Document, [2, 3], scroll=False)
    assert scrolled == []
    _light(Document, [2, 3])
    assert scrolled == [2]


def test_it_follows_what_is_typed_and_keeps_the_last_good_result(window):
    with prism.headless(window, timeout=60) as app:
        document, first = _show(app, window, 8)
        document.replace((0, 0), (0, 0), "// a line above\n")
        document.replace((9, 4), (9, 17), "return x * 4242;")
        app.wait_until(lambda: "4242" in first.listing.text, 20)
        assert first.listing.text.startswith("twice(int):")
        document.replace((9, 4), (9, 5), "?")
        app.wait_until(lambda: "error: " in first.note.value, 20)
        assert first.note.value.startswith("a.cpp:10:") and "4242" in first.document.text


def test_two_results_are_compared_and_what_differs_is_marked(window):
    with prism.headless(window, timeout=60) as app:
        _document, first = _show(app, window, 8)
        side, second = window._assembly, window._assembly._columns[1]
        window._post(lambda: (setattr(second.level, "value", "-O0"), setattr(side._compare, "value", True)))
        app.wait_until(lambda: "not optimised" in second.note.value, 20)
        app.wait_until(lambda: first.document.line_changes and second.document.line_changes, 5)
        assert second.document.line_changes_tinted
        window._post(lambda: setattr(side._compare, "value", False))
        app.wait_until(lambda: not first.document.line_changes, 5)


def test_errors_and_wrong_flags_are_said_in_the_tab(window):
    with prism.headless(window, timeout=60) as app:
        _document, first = _show(app, window, 8)

        def typed(flags):  # on the window's thread, as Enter in the field
            first.flags.value = flags
            window._assembly._compile(first)

        window._post(lambda: typed("-DX='open"))
        app.wait_until(lambda: first.note.value.startswith("The flags: "), 5)
        window._post(lambda: typed("no-such-compiler"))
        app.wait_until(lambda: first.note.value.startswith("no-such-compiler is not installed"), 5)


def test_a_late_answer_does_not_hide_what_is_wrong_with_the_flags(window):
    with prism.headless(window, timeout=60) as app:
        _document, first = _show(app, window, 8)
        side, running, answer = window._assembly, first.stop, first.answer
        done = threading.Event()

        def wrong_flags_then_the_answer():
            first.flags.value = "-DX='open"
            side._compile(first)
            side._arrived(first, running, answer, 0.1)
            done.set()

        window._post(wrong_flags_then_the_answer)
        assert done.wait(5) and first.note.value.startswith("The flags: ")


def test_showing_compiles_once(window, monkeypatch):
    compiled = []
    real = window.core.assembler.compile
    monkeypatch.setattr(window.core.assembler, "compile", lambda *args: compiled.append(args) or real(*args))
    with prism.headless(window, timeout=60) as app:
        _document, first = _show(app, window, 8)
        app.wait_until(lambda: len(first.compiler.options) > 1, 5)
        time.sleep(0.5)
        assert len(compiled) == 1


def test_only_c_and_cpp_editors_have_the_item(window, tmp_path):
    assert "Show Assembly" in editor_items(cpp=True) and "Show Assembly" not in editor_items()
    (tmp_path / "b.py").write_text("x = 1\n")
    with prism.headless(window, timeout=20) as app:
        window.open_file("b.py")
        app.wait_until(lambda: window.current_path == "b.py", 5)
        assert "Show Assembly" not in window._editor_menu_items()
        window._post(window._assembly.show)
        app.wait_until(lambda: window.status.value == "Open a C or C++ file of the project first", 5)
        window.open_file("a.cpp")
        app.wait_until(lambda: window.current_path == "a.cpp", 5)
        assert "Show Assembly" in window._editor_menu_items()
