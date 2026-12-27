"""The pictures of a Markdown page, in a headless window; nothing here goes on the web."""

import prism
import pytest

from candide.app import build_window
from candide.core import page_pictures
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import diagrams
from candide.ui import page_drawings

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
WEB = "https://example.org/b.png"


@pytest.fixture
def asked(monkeypatch):
    addresses = []

    def load(address, page, root, *_):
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


def test_a_picture_written_on_the_disk_shows_and_one_deleted_shows_its_words(tmp_path, monkeypatch):
    loaded = []

    def load(address, page, root, *_):
        file = page_pictures.file_of(address, page, root)
        loaded.append(file.read_text() if file.exists() else None)
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(page_pictures, "load", load)
    window = _open(tmp_path, trusted=False)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: window.status.value == "docs/page.md: no picture for a.png: No such file or directory", 10)
            assert loaded == [None]
            for text in ("one", "two"):
                (tmp_path / "docs" / "a.png").write_text(text)
                window._post(lambda: window._reload_changed({"docs/a.png", "other.png"}))
                app.wait_until(lambda: text in loaded, 10)
            (tmp_path / "docs" / "a.png").unlink()
            window._post(lambda: window._reload_changed({"docs/a.png"}))
            app.wait_until(lambda: loaded[-1] is None, 10)
    finally:
        window.close()


def test_a_web_picture_that_failed_is_asked_again_later_not_at_once(tmp_path, asked, monkeypatch):
    window = _open(tmp_path, trusted=True)
    page = "docs/page.md"
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: WEB in window._page_pictures._failed.get(page, {}), 10)
            window._post(lambda: window._page_pictures._load(page, window.rendered(page), lambda _address: True, lambda _address: True))
            window._post(lambda: window._page_pictures._failed[page].update({WEB: 0.0}))
            window._post(lambda: window._page_pictures._load(page, window.rendered(page), lambda _address: True, lambda _address: True))
            app.wait_until(lambda: asked.count((WEB, page)) == 2, 10)
            assert asked.count(("a.png", page)) == 1
    finally:
        window.close()


def _problems(window):
    return [
        (fact.location.path, fact.location.range.start.line, fact.message, fact.data["severity"])
        for fact in window.core.facts.all("diagnostic")
    ]


def test_every_picture_that_does_not_show_is_a_problem_until_it_does(tmp_path, monkeypatch):
    def load(address, page, root, *_):
        if page_pictures.is_web(address) or not page_pictures.file_of(address, page, root).exists():
            raise ValueError("none")
        raise ValueError("found") if address == "bad.png" else FileNotFoundError(2, "gone")

    monkeypatch.setattr(page_pictures, "load", load)
    window = _open(tmp_path, trusted=True)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: window.status.value == "docs/page.md: 2 pictures do not show, see Problems", 10)
            web = ("docs/page.md", 0, f"no picture for {WEB}: none", "information")
            missing = ("docs/page.md", 0, "no picture for a.png: none", "warning")
            assert sorted(_problems(window)) == sorted([missing, missing, web])  # it is named twice
            monkeypatch.setattr(window.rendered("docs/page.md"), "set_image", lambda *_: None)
            monkeypatch.setattr(page_pictures, "load", lambda *_: page_pictures.PageImage(b"", 1.0))
            window._post(lambda: window._reload_changed({"docs/a.png"}))
            app.wait_until(lambda: _problems(window) == [web], 10)
            window._documents["docs/page.md"].set_text("nothing")
            app.wait_until(lambda: _problems(window) == [], 10)
    finally:
        window.close()


def test_a_formula_is_drawn_and_drawn_again_when_the_window_becomes_light(tmp_path, monkeypatch):
    (tmp_path / "a.md").write_text("where\n$$\n\\frac{a}{b}\n$$\nand $x_1$\n")
    window = build_window(open_workspace(tmp_path), tmp_path / "a.md")
    try:
        with prism.headless(window, timeout=30) as app:
            drawn, given = page_drawings.load, []
            monkeypatch.setattr(page_drawings, "load", lambda *args: given.append(args[-1]) or drawn(*args))
            page = window.rendered("a.md")
            window._post(lambda: (page.set_text("", markdown=True), window._page_pictures.closed("a.md"), window._render("a.md")))
            app.wait_until(lambda: len(given) == 1, 10)
            assert page.images()[0].startswith("candide-formula:") and not window.light
            window._post(lambda: window._set_light(True))
            app.wait_until(lambda: given == [False, True], 10)
            assert not window.core.facts.all("diagnostic")
    finally:
        window.close()


def test_a_mermaid_block_is_drawn_in_its_page_and_a_click_opens_it_in_a_tab(tmp_path):
    (tmp_path / "a.md").write_text("one\n\n```mermaid\npie\n  \"x\" : 1\n```\n\ntwo\n\n```mermaid\nflowchart LR\n  A[Read] --> B{Good?}\n```\n")
    core = open_workspace(tmp_path)
    if core.diagrams is None:
        diagrams.activate(core)
    window = build_window(core, tmp_path / "a.md")
    try:
        with prism.headless(window, timeout=30) as app:
            page = window.rendered("a.md")
            app.wait_until(lambda: len(page.images()) == 2, 10)
            pie, flow = page.images()
            for address in (pie, flow):
                image = page_drawings.draw(address, light=False)
                width, height = page_pictures.size_of(image.data)
                assert width > 100 and height > 50 and image.data != page_drawings.draw(address, light=True).data
            window._post(lambda: window._follow_in_page("a.md", flow))
            app.wait_until(lambda: window.current_file.value == "diagram:a.md#2", 10)
            window._post(lambda: window._follow_in_page("", flow))  # of a chat
            app.wait_until(lambda: window.current_file.value == "diagram:agent:chat flowchart", 10)
            assert not window.core.facts.all("diagnostic")
    finally:
        window.close()


def test_a_page_of_notes_links_by_name(tmp_path):
    window = _open(tmp_path, trusted=True)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: "docs/page.md" in window._documents, 10)
            window._documents["docs/page.md"].set_text("---\ntitle: One\n---\nSee [[page|this one]].")
            app.wait_until(lambda: "See this one." in window.rendered("docs/page.md").text, 10)
            assert "title: One\n" in window.rendered("docs/page.md").text
    finally:
        window.close()
