"""PDF files in a tab, and a LaTeX paper beside its text: made, shown at the caret's line, and back."""

import sys

import prism
import pytest
from pdf_help import locked_pdf, small_pdf

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.pdf_file import PdfError
from plugins.test_papers import tools, written  # noqa: F401  (a fixture)

pytest.importorskip("pypdfium2")


@pytest.fixture
def window(tmp_path, tools):  # noqa: F811
    root = written(tmp_path)
    (root / "book.pdf").write_bytes(small_pdf())
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _see(window, path):
    window._post(lambda: window._activated(window.tree_source.id_of(path)))
    window.app.wait_until(lambda: window.current_file.value == f"page:{path}", 20)
    page = window._file_pages._pages[f"page:{path}"]
    window.app.wait_until(lambda: page.note.value.startswith("Page 1 of"), 20)
    return page


def test_a_pdf_is_looked_through(window):
    app, page = window.app, _see(window, "book.pdf")
    app.wait_until(lambda: page.has_chapters.value, 20)
    page.chapters_button.value += 1
    app.wait_until(lambda: window.quick_open.open, 20)
    window._post(dict(window._quick.choices)["Second   2"])
    app.wait_until(lambda: page.pages.page == 1 and page.note.value == "Page 2 of 2", 20)
    window._post(lambda: page.pages.go_to(0))
    app.wait_until(lambda: page.pages.page == 0, 20)
    window._post(page.find.focus)
    app.type_text("waves")
    app.press_keys(["Enter"])
    app.wait_until(lambda: page.note.value == "1 of 2, page 1 of 2", 20)
    page.after.value += 1
    app.wait_until(lambda: page.note.value == "2 of 2, page 2 of 2", 20)
    page.before.value += 1
    app.wait_until(lambda: page.note.value == "1 of 2, page 1 of 2", 20)
    window._post(lambda: page._clicked(0, 40, 45, False))
    app.wait_until(lambda: page.pages.page == 1, 20)


def test_the_text_of_a_page_is_copied(window, monkeypatch):
    copied = []
    monkeypatch.setattr("candide.ui.pdf_page.copy_text", copied.append)
    page = _see(window, "book.pdf")
    window._post(lambda: page._copy("Copy the Page's Text"))
    window.app.wait_until(lambda: copied and "Hello waves" in copied[0], 20)
    window._post(lambda: page._copy("Copy"))
    window.app.wait_until(lambda: "Select some text" in window.status.value, 20)


def test_the_text_of_a_page_that_cannot_be_read_says_so(window, monkeypatch):
    def unreadable(*_args):
        raise PdfError("it cannot be read")

    monkeypatch.setattr("candide.ui.pdf_page.pdf_file.text_of", unreadable)
    page = _see(window, "book.pdf")
    window._post(lambda: page._copy("Copy the Page's Text"))
    window.app.wait_until(lambda: page.note.value == "it cannot be read", 20)


def test_a_pdf_with_a_password_asks_for_it(window):
    app = window.app
    (window.core.workspace.root / "locked.pdf").write_bytes(locked_pdf("sea"))
    window._post(lambda: window._file_pages.open("locked.pdf"))
    app.wait_until(lambda: "page:locked.pdf" in window._file_pages._pages, 20)
    page = window._file_pages._pages["page:locked.pdf"]
    app.wait_until(lambda: page.locked.value, 20)
    assert page.note.value == "Not shown: it asks for a password"
    for said, answer in (("lake", "Not shown: this is not its password"), ("sea", "Page 1 of 1")):
        app.type_text(said)
        app.press_keys(["Enter"])
        app.wait_until(lambda: page.note.value == answer and page.password.value == "", 20)
    assert not page.locked.value
    window._post(page.find.focus)
    app.type_text("hidden")
    app.press_keys(["Enter"])
    app.wait_until(lambda: page.note.value == "1 of 1, page 1 of 1", 20)


def test_what_is_no_pdf_says_so(window):
    (window.core.workspace.root / "bad.pdf").write_text("no")
    window._post(lambda: window._file_pages.open("bad.pdf"))
    window.app.wait_until(lambda: "bad.pdf" in str(window.current_file.value) and "not a PDF" in window._file_pages._pages["page:bad.pdf"].note.value, 20)


@pytest.mark.skipif(sys.platform == "win32", reason="the fake program is a script")
def test_a_paper_is_made_beside_its_text_and_followed_both_ways(window):
    app, side = window.app, window._papers
    window._post(lambda: window._open("parts/method.tex"))
    app.wait_until(lambda: window.current_path == "parts/method.tex", 20)
    assert "latex" in window._menu_bar._there() and "Show in the PDF" in window._editor_menu_items()
    window._post(lambda: window.core.commands.run("window.show_in_pdf"))
    app.wait_until(lambda: "Make the PDF first" in window.status.value, 20)
    window._post(window._runs.file)
    app.wait_until(lambda: "paper.pdf is made" in window.status.value and side._shown["parts/method.tex"].value, 30)
    app.wait_until(lambda: "parts/method.tex" in side._pages and side._pages["parts/method.tex"].note.value == "Page 1 of 2", 20)
    page = side._pages["parts/method.tex"]
    window._post(side.show_line)
    app.wait_until(lambda: page.pages.page == 1, 20)
    window._post(lambda: page._clicked(0, 40, 45, True))
    app.wait_until(lambda: window.current_path == "paper.tex" and window._documents["paper.tex"].caret[0] == 2, 20)


def test_a_paper_that_failed_is_not_offered_to_a_debugger(window):
    window._runs.in_panel = "paper.tex"
    assert not window._runs.can_debug
    window._runs.in_panel = "a.py"
    assert window._runs.can_debug
