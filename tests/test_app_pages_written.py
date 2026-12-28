"""What helps one who writes a Markdown page: pictures pasted, tables aligned, lists that go on."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

PNG = b"\x89PNG\0"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "doc").mkdir()
    (tmp_path / "doc/guide.md").write_text("- one")
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / "README.md").write_text("# How to install\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _shown(window, path, line, byte):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: path in window._documents, 20)
    document = window._documents[path]
    window._post(lambda: (document.set_caret(line, byte), document.focus()))
    window.app.wait_until(lambda: document.caret == (line, byte), 20)
    return document


def test_a_list_goes_on_and_a_picture_is_kept_beside_the_page(window, tmp_path):
    document = _shown(window, "doc/guide.md", 0, 5)
    window.app.press_keys(["Enter"])
    window.app.wait_until(lambda: document.text == "- one\n- ", 20)
    prism._set_clipboard_image("image/png", PNG)
    prism.paste()
    window.app.wait_until(lambda: document.text == "- one\n- ![picture](images/guide-1.png)", 20)
    window.app.wait_until(lambda: window.status.value == "Saved as doc/images/guide-1.png", 20)
    window.app.type_text("The orbit")  # what it shows is typed first
    window.app.wait_until(lambda: document.text == "- one\n- ![The orbit](images/guide-1.png)", 20)
    assert (tmp_path / "doc/images/guide-1.png").read_bytes() == PNG


def test_a_picture_has_no_place_in_a_program(window, tmp_path):
    document = _shown(window, "a.py", 0, 0)
    prism._set_clipboard_image("image/png", PNG)
    prism.paste()
    window.app.wait_until(lambda: "can be pasted in a Markdown" in window.status.value, 20)
    assert document.text == "a = 1\n" and not (tmp_path / "images").exists()


def test_format_document_aligns_the_tables(window):
    document = _shown(window, "doc/guide.md", 0, 5)
    window._post(lambda: window._changing.replace_text("doc/guide.md", "a|b\n-|-\nlong|1\n\nc|d\n-|-\nlong|1\n"))
    window._post(lambda: (document.set_caret(0, 0), document.set_caret(2, 1, extend=True), window._edit_chosen("Format Selection")))
    first = "| a    | b   |\n| ---- | --- |\n| long | 1   |\n"
    window.app.wait_until(lambda: document.text == first + "\nc|d\n-|-\nlong|1\n", 20)
    window._post(lambda: window._edit_chosen("Format Document"))
    window.app.wait_until(lambda: document.text == first + "\n" + first.replace("a ", "c ").replace("b ", "d "), 20)
    window._post(lambda: window._edit_chosen("Format Document"))
    window.app.wait_until(lambda: window.status.value == "Nothing to align in it", 20)


def test_a_link_is_completed_with_the_files_of_the_project_and_the_headings(window):
    document = _shown(window, "doc/guide.md", 0, 5)
    window.app.type_text(" [see](../RE")
    window.app.press_keys(["Ctrl+Space"])
    window.app.wait_until(lambda: window._offered("doc/guide.md", *document.caret)[0][1] == "../README.md", 20)
    window.app.press_keys(["Enter"])
    window.app.wait_until(lambda: document.text == "- one [see](../README.md", 20)
    window.app.type_text("#")
    window.app.press_keys(["Ctrl+Space", "Enter"])
    window.app.wait_until(lambda: document.text == "- one [see](../README.md#how-to-install", 20)


def test_a_paper_is_completed_with_its_labels_and_bibliography_without_a_language_server(window, tmp_path):
    (tmp_path / "refs.bib").write_text("@article{sun2020, title={The Sun}}\n")
    (tmp_path / "paper.tex").write_text("\\label{eq:speed}\n\n")
    window.app.wait_until(lambda: "refs.bib" in window.core.workspace.files(), 20)
    document = _shown(window, "paper.tex", 1, 0)
    window.app.type_text("\\cite{su")
    window.app.wait_until(lambda: [item[:3] for item in window._offered("paper.tex", *document.caret)] == [("sun2020", "sun2020", "The Sun")], 20)
    window.app.press_keys(["Ctrl+Space", "Enter"])
    window.app.wait_until(lambda: "\\cite{sun2020" in document.text, 20)
