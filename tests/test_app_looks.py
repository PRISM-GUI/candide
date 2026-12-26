"""In the window: names coloured by the language server, hints within the lines, snippets, and who wrote each line."""

import concurrent.futures

import pytest

import prism

from candide.app import build_window
from candide.core.code_model import Coloured, Completion, Hint
from candide.core.core import open_workspace
from candide.core.location import Position
from candide.core.trust import Trust
from candide.plugins.git_blame import GitBlame
from git_help import commit, git, made, shown

TEXT = "class Road:\n    pass\n\n\ny = Road()\n"


def _answer(value):
    done = concurrent.futures.Future()
    done.set_result(value)
    return done


@pytest.fixture
def answers(monkeypatch):
    """The language server's, for every file."""
    from candide.core.code_model import CodeModel

    said = {"colours": [Coloured(0, (6, 10), "class"), Coloured(4, (4, 8), "class")], "hints": [Hint(Position(4, 1), ": Road")]}
    monkeypatch.setattr(CodeModel, "colours_async", lambda self, path: _answer(said["colours"]))
    monkeypatch.setattr(CodeModel, "hints_async", lambda self, path, lines: _answer(said["hints"]))
    return said


@pytest.fixture
def window(tmp_path, answers):
    (tmp_path / "a.py").write_text(TEXT)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window.app = app
            window._post(lambda: window.open_file("a.py"))
            app.wait_until(lambda: window.current_file.value == "a.py", 10)
            yield window
    finally:
        window.close()


def test_names_have_the_colour_of_what_they_are_after_an_edit_too(window, answers):
    document = window._documents["a.py"]
    window.app.wait_until(lambda: document.semantic_spans == [(0, 6, 10, "type"), (4, 4, 8, "type")], 10)
    assert document.inlay_hints == []
    answers["colours"] = [Coloured(1, (6, 10), "class")]
    window._post(lambda: document.replace((0, 0), (0, 0), "\n"))
    window.app.wait_until(lambda: document.semantic_spans == [(1, 6, 10, "type")], 10)


def test_hints_come_and_go_with_the_menu(window):
    document = window._documents["a.py"]
    window._post(lambda: window.core.commands.run("window.code_hints"))
    window.app.wait_until(lambda: document.inlay_hints == [(4, 1, ": Road")], 10)
    assert window.core.settings.current.code_hints
    window._post(lambda: window._settings.show())
    window.app.wait_until(lambda: window.st_code_hints.value, 10)
    window.st_code_hints.value = False
    window.app.wait_until(lambda: document.inlay_hints == [], 10)


def test_the_headers_kept_at_the_top_go_with_the_menu_and_the_settings(window, tmp_path):
    document = window._documents["a.py"]
    window.app.wait_until(lambda: document.kept_heads == 4, 10)
    window._post(lambda: window.core.commands.run("window.kept_headers"))
    window.app.wait_until(lambda: document.kept_heads == 0, 10)
    (tmp_path / "b.py").write_text(TEXT)
    (tmp_path / "c.md").write_text("* one\n  * two\n")
    window._post(lambda: window.open_file("b.py"))
    window.app.wait_until(lambda: "b.py" in window._documents, 10)
    assert window._documents["b.py"].kept_heads == 0
    window._post(lambda: window._settings.show())
    window.app.wait_until(lambda: not window.st_kept_headers.value, 10)
    window.st_kept_headers.value = True
    window.app.wait_until(lambda: window._documents["b.py"].kept_heads == 4, 10)
    window._post(lambda: window.open_file("c.md"))
    window.app.wait_until(lambda: "c.md" in window._documents, 10)
    assert window._documents["c.md"].kept_heads == 0
    window._post(lambda: window.core.settings.set("neovim", True))
    window.app.wait_until(lambda: document.kept_heads == 0, 10)


def test_a_completion_with_places_to_fill_in(window, monkeypatch):
    document = window._documents["a.py"]
    monkeypatch.setattr(
        type(window.core.code_model), "completions_async", lambda self, loc: _answer([Completion("area", "area(${1:width})$0", "", True)])
    )
    window._post(lambda: (document.focus(), document.set_caret(5, 0)))
    window.app.type_text("ar")
    window.app.wait_until(lambda: document.text.endswith("ar"), 10)
    window.app.wait_until(lambda: window._lsp.completions("a.py", document, 5, 2) != [], 10)
    window.app.press_keys(["Ctrl+Space"])
    window.app.press_keys(["Enter"])
    window.app.wait_until(lambda: document.text.endswith("area(width)"), 10)
    window.app.type_text("3")
    window.app.wait_until(lambda: document.text.endswith("area(3)"), 10)


def test_who_wrote_each_line_and_a_click_on_one(tmp_path):
    root = made(tmp_path, a_txt="one\ntwo\nthree\n")
    second = commit(root, "fix the router", a_txt="one\n2\nthree\n")
    with shown(root) as (window, app):
        window.open_file("a.txt")
        app.wait_until(lambda: "a.txt" in window._documents, 10)
        window._post(lambda: window.core.commands.run("window.authors"))
        document = window._documents["a.txt"]
        app.wait_until(lambda: len(document.margin_texts) == 3, 10)
        assert [(first, count, text) for first, count, text, _tip in document.margin_texts] == [
            (0, 1, "Test, just now"), (1, 1, "Test, just now"), (2, 1, "Test, just now")
        ]
        window._post(lambda: window._git.authors.clicked("a.txt", 1))
        app.wait_until(lambda: second in window.log_text.text, 10)
        window._post(lambda: document.replace((0, 0), (0, 0), "zero\n"))
        app.wait_until(lambda: [first for first, *_ in document.margin_texts] == [1, 2, 3], 10)
        window._post(window._save)
        app.wait_until(lambda: (root / "a.txt").read_text().startswith("zero"), 10)
        commit(root, "count from zero", **{})
        app.wait_until(lambda: document.margin_texts and document.margin_texts[0][3].startswith("count from zero"), 20)
        window._post(lambda: window.core.commands.run("window.authors"))
        app.wait_until(lambda: document.margin_texts == [], 10)


def test_no_git_runs_for_the_authors_in_a_repository_that_is_not_trusted(tmp_path, monkeypatch):
    """The choice is kept from another project; this one's configuration may name programs."""
    root = made(tmp_path, a_txt="one\n")
    monkeypatch.setattr(Trust, "trusts", lambda *_args: False)
    asked = []
    monkeypatch.setattr(GitBlame, "whole", lambda _self, path, _text: asked.append(path) or _answer(None))
    core = open_workspace(root)
    core.settings.set("line_authors", True)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=30) as app:
            window.open_file("a.txt")
            app.wait_until(lambda: "a.txt" in window._documents, 10)
            done = []
            window._post(lambda: (window._git.shown("a.txt"), done.append(True)))
            app.wait_until(lambda: done, 10)
            assert asked == []
            monkeypatch.setattr(Trust, "trusts", lambda *_args: True)
            window._post(window._git._trusted)
            app.wait_until(lambda: asked, 10)
    finally:
        window.close()


def test_a_file_shown_later_has_its_authors_too(tmp_path):
    root = made(tmp_path, a_txt="one\n", b_txt="two\n")
    with shown(root) as (window, app):
        window.open_file("a.txt")
        app.wait_until(lambda: "a.txt" in window._documents, 10)
        window._post(lambda: window.core.commands.run("window.authors"))
        app.wait_until(lambda: window._documents["a.txt"].margin_texts, 10)
        window._post(lambda: window.open_file("b.txt"))
        app.wait_until(lambda: "b.txt" in window._documents and window._documents["b.txt"].margin_texts, 10)
        (root / "new.txt").write_text("x\n")
        window._post(lambda: window.open_file("new.txt"))
        app.wait_until(lambda: "new.txt" in window._documents, 10)
    with shown(root) as (window, app):  # the choice is kept
        window.open_file("a.txt")
        app.wait_until(lambda: "a.txt" in window._documents and window._documents["a.txt"].margin_texts, 10)
        assert window._documents["new.txt"].margin_texts == []
        assert git(root, "status", "--short").strip() == "?? new.txt"


def test_the_lines_of_the_indentation_and_the_spaces_go_with_the_menu_and_the_settings(window, tmp_path):
    document = window._documents["a.py"]
    window.app.wait_until(lambda: document.indent_guides and not document.spaces_shown, 10)
    window._post(lambda: window.core.commands.run("window.spaces_shown"))
    window.app.wait_until(lambda: document.spaces_shown, 10)
    (tmp_path / "c.md").write_text("* one\n  * two\n")
    window._post(lambda: window.open_file("c.md"))
    window.app.wait_until(lambda: "c.md" in window._documents and window._documents["c.md"].spaces_shown, 10)
    assert not window._documents["c.md"].indent_guides
    window._post(lambda: window._settings.show())
    window.app.wait_until(lambda: window.st_popup.open and window.st_indent_guides.value, 10)
    window.st_indent_guides.value = False
    window.app.wait_until(lambda: not document.indent_guides, 10)


def test_the_caret_goes_to_the_matching_bracket(window):
    document = window._documents["a.py"]
    window._post(lambda: (document.replace((0, 0), (0, 0), "f(a, [b])\n"), document.set_caret(0, 7), document.focus()))
    window.app.wait_until(lambda: document.caret == (0, 7), 10)
    window.app.press_keys(["Ctrl+Shift+\\"])
    window.app.wait_until(lambda: document.caret == (0, 5), 10)
    window._post(lambda: window._edit_chosen("Select to Matching Bracket"))
    window.app.wait_until(lambda: document.selection == ((0, 5), (0, 8)), 10)
