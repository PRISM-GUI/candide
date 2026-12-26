"""The Search panel of the window."""

import threading

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.ui import search_window
from candide.ui.search import Hit
from candide.ui.search_view import HitsTree, summary


@pytest.fixture
def window(tmp_path, request):
    for name, text in getattr(request, "param", {}).items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/b.py").write_text("y = 2\nreturn needle\nneedles = needle\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _rows(window):
    return [row.label for row in window.se_rows.rows()]


def test_the_search_key_opens_the_panel_ready_to_type_and_a_line_opens_its_place(window):
    with prism.headless(window, timeout=10) as app:
        app.press_keys(["Ctrl+Shift+F"])
        app.type_text("needle")
        app.wait_until(lambda: _rows(window) == ["b.py", "2  return needle", "3  needles = needle"], 5)
        assert window.se_summary.value == "3 in 1 file"
        window._post(lambda: window.se_source.activate(window.se_source.child_at(window.se_source.root_at(0), 0)))
        app.wait_until(lambda: window.current_path == "src/b.py", 5)
        app.wait_until(lambda: window._documents["src/b.py"].caret == (1, 7), 5)


def test_the_options_and_the_files_asked_for_narrow_the_search(window):
    with prism.headless(window, timeout=10) as app:
        window.se_query.value = "needle"
        app.wait_until(lambda: window.se_summary.value == "3 in 1 file", 5)
        window.se_words.checked = True
        window._post(window._search.refresh)
        app.wait_until(lambda: window.se_summary.value == "2 in 1 file", 5)
        window.se_where.value = "!src"
        app.wait_until(lambda: window.se_summary.value == "Nothing found", 5)
        window.se_where.value = ""
        window.se_regex.checked = True
        window.se_query.value = "("
        app.wait_until(lambda: "Not a regular expression" in window.se_summary.value, 5)
        window.se_query.value = ""
        app.wait_until(lambda: window.se_summary.value == "" and _rows(window) == [], 5)


@pytest.mark.parametrize("window", [{"c.py": "a = 1  # TODO: name it\ntodo = 2\nTODOS = []\n# FIXME\n"}], indirect=True)
def test_the_notes_left_in_the_code_are_listed(window):
    with prism.headless(window, timeout=10) as app:
        window.se_query.value, window.se_where.value = "needle", "src"
        window.core.commands.run("window.code_notes")
        app.wait_until(lambda: _rows(window) == ["c.py", "1  a = 1  # TODO: name it", "4  # FIXME"], 5)
        assert "search" in window.layout.shown


def test_lines_show_before_the_search_is_over(window, monkeypatch):
    go_on = threading.Event()

    def texts(_where):
        yield "a.py", "needle\n"
        yield "a.py", ""
        go_on.wait(5)
        yield "b.py", "needle\n"

    monkeypatch.setattr(window._search, "texts", texts)
    monkeypatch.setattr(search_window, "_SHOW_EVERY", 0)
    with prism.headless(window, timeout=10) as app:
        window.se_query.value = "needle"
        app.wait_until(lambda: window.se_summary.value == "1 in 1 file, searching\u2026", 5)
        assert _rows(window) == ["a.py", "1  needle"]
        go_on.set()
        app.wait_until(lambda: window.se_summary.value == "2 in 2 files", 5)


def test_a_click_on_an_option_searches_again(window):
    with prism.headless(window, timeout=10) as app:
        app.press_keys(["Ctrl+Shift+F"])
        app.type_text("NEEDLE")
        app.wait_until(lambda: window.se_summary.value == "3 in 1 file", 5)
        app.press_keys(["Tab", "Space"])
        app.wait_until(lambda: window.se_case.checked, 5)
        app.wait_until(lambda: window.se_summary.value == "Nothing found", 5)


def test_the_selected_text_is_searched_for(window):
    with prism.headless(window, timeout=10) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        window._documents["a.py"].jump_to(0, 0, end=(0, 5))
        app.wait_until(lambda: window._documents["a.py"].selection == ((0, 0), (0, 5)), 5)
        window._post(window._search.show)
        app.wait_until(lambda: window.se_query.value == "x = 1" and window.se_summary.value == "1 in 1 file", 5)


def test_replace_in_files_shows_the_replacement_and_starts_there_with_a_selection(window):
    with prism.headless(window, timeout=10) as app:
        app.press_keys(["Ctrl+Shift+H"])
        app.wait_until(lambda: window.se_replace_row.value and window.se_replacing.checked, 5)
        app.type_text("needle")
        app.wait_until(lambda: window.se_query.value == "needle", 5)
        window.open_file("src/b.py")
        app.wait_until(lambda: window.current_path == "src/b.py", 5)
        window._documents["src/b.py"].jump_to(1, 7, end=(1, 13))
        app.wait_until(lambda: window._documents["src/b.py"].selection == ((1, 7), (1, 13)), 5)
        app.press_keys(["Ctrl+Shift+H"])
        app.wait_until(lambda: window.se_summary.value == "3 in 1 file", 5)
        app.type_text("pin")
        app.wait_until(lambda: window.se_replace_with.value == "pin", 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: window.se_replace_popup.open, 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: "pins = pin" in window._documents["src/b.py"].text, 5)


@pytest.mark.parametrize("window", [{"c.py": "needle needle\nneedle\n"}], indirect=True)
def test_replacing_edits_the_open_file_and_writes_the_others(window, tmp_path):
    with prism.headless(window, timeout=10) as app:
        window.open_file("src/b.py")
        app.wait_until(lambda: window.current_path == "src/b.py", 5)
        window.se_query.value = "needle"
        app.wait_until(lambda: window.se_summary.value == "6 in 2 files", 5)
        source = window.se_source
        window._post(lambda: setattr(window.se_rows, "selected", source.child_at(source.root_at(0), 1)))
        window._post(lambda: window._search._chosen("Leave out"))
        app.wait_until(lambda: window.se_summary.value == "5 in 2 files", 5)
        window.se_replace_with.value = "pin"
        window._post(window._search._ask_replace)
        app.wait_until(lambda: window.se_replace_popup.open, 5)
        assert window.se_replace_text.value.startswith("Replace “needle” with “pin”, 5 in 2 files? 1 of the files is not open")
        window._post(window._search._replace)
        app.wait_until(lambda: window.status.value == "Replaced 5", 5)
        assert (tmp_path / "c.py").read_text() == "pin pin\nneedle\n"
        app.wait_until(lambda: window._documents["src/b.py"].text == "y = 2\nreturn pin\npins = pin\n", 5)
        assert "needle" in (tmp_path / "src/b.py").read_text()  # open: an edit, not saved
        app.wait_until(lambda: window.se_summary.value == "1 in 1 file", 5)
        assert window.se_can_undo.value
        window._post(window._search._undo)
        app.wait_until(lambda: window.status.value == "The replacement is undone", 5)
        assert (tmp_path / "c.py").read_text() == "needle needle\nneedle\n"
        assert window._documents["src/b.py"].text == "y = 2\nreturn needle\nneedles = needle\n"
        assert not window.se_can_undo.value


def test_results_say_how_many_and_copy_as_places():
    tree = HitsTree()
    hits = [Hit("src/b.py", 1, 0, "  a a", 2), Hit("c.py", 0, 0, "a")]
    tree.show(hits)
    first = tree.root_at(0)
    assert (tree.label(first), tree.note(first)) == ("b.py", "2  src")
    assert tree.text() == "src/b.py:2: a a\nc.py:1: a"
    assert tree.text_of(tree.child_at(first, 0)) == "src/b.py:2: a a"
    assert summary(hits, 100) == "3 in 2 files"
    assert summary(hits, 2).startswith("First 3 in 2 files")
