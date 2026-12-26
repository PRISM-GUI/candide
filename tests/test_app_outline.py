from concurrent.futures import Future

import prism
import pytest

from candide.app import build_window
from candide.core.code_model import Symbol
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range

CODE = "class Shape:\n    def area(self):\n        return 1\n\n\ndef main():\n    pass\n"


def _symbol(name, kind, first, last, column=0):
    return Symbol(name, kind, Location("a.py", Range(Position(first, column), Position(first, column + 1))), extent=Range(Position(first, 0), Position(last, 80)))


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text(CODE)
    (tmp_path / "b.md").write_text("# One\n\n## Two\n\ntext\n")
    window = build_window(open_workspace(tmp_path))
    window.told = [_symbol("Shape", "class", 0, 2, 6), _symbol("area", "method", 1, 2, 8), _symbol("main", "function", 5, 6, 4)]

    def answer(path):
        done = Future()
        done.set_result(window.told if path == "a.py" else [])
        return done

    window.core.code_model.document_symbols_async = answer
    try:
        with prism.headless(window, timeout=30) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _rows(window):
    return [(row.label, row.depth, row.selected) for row in window.ol_tree.rows()]


def _open(window, path):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: window.current_path == path, 20)


def test_it_shows_the_file_in_front_and_follows_the_caret(window):
    assert _rows(window) == []
    _open(window, "a.py")
    window.app.wait_until(lambda: _rows(window) == [("Shape", 0, True), ("area", 1, False), ("main", 0, False)], 20)
    window._post(lambda: window._documents["a.py"].set_caret(6, 0))
    window.app.wait_until(lambda: _rows(window)[2] == ("main", 0, True), 20)
    area = window.ol_source.child_at(window.ol_source.root_at(0), 0)
    window._post(lambda: window._outline._go(area))
    window.app.wait_until(lambda: window._documents["a.py"].caret == (1, 8), 20)
    _open(window, "b.md")
    window.app.wait_until(lambda: [row[:2] for row in _rows(window)] == [("One", 0), ("Two", 1)], 20)


def test_what_is_closed_stays_closed_while_the_file_is_edited(window):
    _open(window, "a.py")
    window.app.wait_until(lambda: len(_rows(window)) == 3, 20)
    window._post(lambda: window._documents["a.py"].set_caret(6, 0))
    window._post(lambda: window.ol_tree.collapse(window.ol_source.root_at(0)))
    window.app.wait_until(lambda: [row[0] for row in _rows(window)] == ["Shape", "main"], 20)
    window.told = [*window.told, _symbol("more", "function", 8, 9)]
    window._post(lambda: window._documents["a.py"].set_text(CODE + "\ndef more():\n    pass\n"))
    window.app.wait_until(lambda: [row[0] for row in _rows(window)] == ["Shape", "main", "more"], 20)


def test_a_server_that_had_nothing_to_say_is_asked_again_once_it_has_read_the_file(window):
    symbols, window.told = window.told, []
    _open(window, "a.py")
    window.app.wait_until(lambda: window.ol_note.value.startswith("Nothing to show"), 20)
    window.told = symbols
    window.core.facts.replace("test", "a.py", [Fact("diagnostic", symbols[0].location, "test", 0, "odd", data={"severity": "warning"})])
    window.app.wait_until(lambda: len(_rows(window)) == 3, 20)


def test_a_paper_shows_its_sections_without_a_language_server(window):
    (window.core.workspace.root / "paper.tex").write_text("\\section{Method}\n\\subsection{Data}\n")
    _open(window, "paper.tex")
    window.app.wait_until(lambda: [row[:2] for row in _rows(window)] == [("Method", 0), ("Data", 1)], 20)


def test_an_xml_file_shows_its_elements_while_it_is_written(window):
    (window.core.workspace.root / "menu.xml").write_text('<menu>\n  <item id="open"/>\n</menu>\n')
    _open(window, "menu.xml")
    window.app.wait_until(lambda: [row[:2] for row in _rows(window)] == [("menu", 0), ("item open", 1)], 20)
    window._post(lambda: window._documents["menu.xml"].set_text('<menu>\n  <item id="open"/>\n  <item id="save"\n</menu>\n'))
    window.app.wait_until(lambda: [row[:2] for row in _rows(window)] == [("menu", 0), ("item open", 1)], 20)
    window._post(lambda: window._documents["menu.xml"].set_text('<menu>\n  <item id="open"/>\n  <item id="save"/>\n</menu>\n'))
    window.app.wait_until(lambda: [row[0] for row in _rows(window)] == ["menu", "item open", "item save"], 20)


def test_it_says_that_the_language_server_still_reads(window):
    window.told, model = [], type(window.core.code_model)
    settles = [True]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(model, "settling", property(lambda _self: settles[0]))
        _open(window, "a.py")
        window.app.wait_until(lambda: "reads it" in window.ol_note.value, 20)
        settles[0] = False
        window.app.wait_until(lambda: "Nothing to show" in window.ol_note.value, 20)
