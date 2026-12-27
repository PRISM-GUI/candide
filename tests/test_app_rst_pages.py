"""A reStructuredText file and its page beside it, in a headless window."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")

INDEX = """Speasy
======

Reads *space physics* data, see :doc:`user/first`.

.. note::

   Say :func:`speasy.get_data`.
"""
FIRST = "First steps\n===========\n\n" + "words\n\n" * 40 + "Getting data\n------------\n\n.. include:: ../said.rst\n"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "docs" / "user").mkdir(parents=True)
    (tmp_path / "docs" / "index.rst").write_text(INDEX, encoding="utf-8")
    (tmp_path / "docs" / "user" / "first.rst").write_text(FIRST, encoding="utf-8")
    (tmp_path / "docs" / "said.rst").write_text("Said elsewhere.\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path), tmp_path / "docs" / "index.rst")
    yield window
    window.close()


def test_the_page_is_beside_its_file_and_follows_what_is_typed(window):
    path = "docs/index.rst"
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: "space physics data, see First steps" in window.rendered(path).text, 10)
        assert "speasy.get_data" in window.rendered(path).text and "::" not in window.rendered(path).text
        window._documents[path].set_text("Other\n=====\n")
        app.wait_until(lambda: window.rendered(path).text.strip() == "Other", 10)
    assert prism._texts(window).count("Preview") == 1


def test_a_link_opens_the_other_page_at_its_heading_and_its_parts_are_the_open_files(window):
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.current_path == "docs/index.rst", 10)
        window._post(lambda: window._follow_in_page("docs/index.rst", "user/first.rst#getting-data"))
        app.wait_until(lambda: window.current_path == "docs/user/first.rst" and window._documents["docs/user/first.rst"].caret[0] == 83, 10)
        app.wait_until(lambda: "Said elsewhere." in window.rendered("docs/user/first.rst").text, 10)


def test_a_page_that_cannot_be_read_says_so_in_the_log_and_leaves_the_file(window, monkeypatch, caplog):
    from candide.core import rst_page

    def fails(*_args):
        raise RuntimeError("broken")

    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.rendered("docs/index.rst").text, 10)
        monkeypatch.setattr(rst_page, "markdown_of", fails)
        window._documents["docs/index.rst"].set_text("Other\n")
        app.wait_until(lambda: "cannot show docs/index.rst as a page" in caplog.text, 10)
    assert window._documents["docs/index.rst"].text == "Other\n"


def test_the_outline_has_its_titles(window):
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: (window._open("docs/user/first.rst"), window._reveal_panel("outline")))
        app.wait_until(lambda: [entry.symbol.name for entry in window.ol_source.entries] == ["First steps", "Getting data"], 10)
