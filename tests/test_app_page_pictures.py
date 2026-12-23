"""The pictures of a Markdown page, in a headless window; nothing here goes on the web."""

import prism
import pytest

from candide.app import build_window
from candide.core import page_pictures
from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
WEB = "https://example.org/b.png"


@pytest.fixture
def asked(monkeypatch):
    addresses = []

    def load(address, page, root):
        addresses.append((address, page.relative_to(root).as_posix()))
        raise ValueError("none")

    monkeypatch.setattr(page_pictures, "load", load)
    return addresses


def _open(tmp_path, *, trusted, web=True):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "page.md").write_text(f"![a](a.png) ![b]({WEB}) ![a](a.png)\n")
    if trusted:
        Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path), tmp_path / "docs" / "page.md")
    if not web:
        window.core.settings.set("web_pictures", False)
    return window


def test_each_picture_is_asked_once_and_a_new_one_when_it_is_written(tmp_path, asked):
    window = _open(tmp_path, trusted=True)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: sorted(asked) == [("a.png", "docs/page.md"), (WEB, "docs/page.md")], 10)
            source = window._documents["docs/page.md"]
            source.set_text(source.text + "\n![c](c.png)")
            app.wait_until(lambda: ("c.png", "docs/page.md") in asked, 10)
            assert len(asked) == 3
    finally:
        window.close()


def test_a_folder_not_trusted_asks_nothing_of_the_web(tmp_path, asked):
    window = _open(tmp_path, trusted=False)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: asked, 10)
            window._documents["docs/page.md"].set_text("![c](c.png) " + f"![b]({WEB})")
            app.wait_until(lambda: len(asked) == 2, 10)
            assert [address for address, _page in asked] == ["a.png", "c.png"]
    finally:
        window.close()


def test_a_picture_that_cannot_be_read_leaves_its_words(tmp_path, monkeypatch):
    monkeypatch.setattr(page_pictures, "load", lambda *_: page_pictures.PageImage(b"no image", 1.0))
    window = _open(tmp_path, trusted=True)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: window.rendered("docs/page.md").text.strip() == "a b a", 10)
            app.wait_until(lambda: window._page_pictures._loaders._work_queue.empty(), 10)
    finally:
        window.close()
