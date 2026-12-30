"""The pictures an agent names in its words; nothing here goes on the web."""

import os
import pathlib
import threading
import time

import prism
import pytest

from candide.core import page_pictures
from candide.core.formula_pictures import address_of
from candide.ui.chat_pictures import ChatPictures

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
WEB = "https://example.org/b.png?a=1&b=2"
_LOAD = page_pictures.load


class Document:
    def __init__(self):
        self.named, self.given = [], []

    def images(self):
        return list(self.named)

    def set_image(self, address, data, scale=1.0, depth=None):
        self.given.append((address, data))


class Menu:
    def on_open(self, items):
        self.items = items

    def on_choice(self, chosen):
        self.choose = chosen


@pytest.fixture
def chat(monkeypatch):
    class Rig:
        document, menu, said, loaded, trouble = Document(), Menu(), [], [], None

        def drawn(self, root, *named):
            self.document.named = list(named)
            self.pictures.drawn(root)

        def wait(self, done):
            end = time.monotonic() + 30  # a ceiling, not a pause: a formula is drawn on a worker, slow on a busy computer
            while not done():
                assert time.monotonic() < end, "timed out"
                time.sleep(0.01)

    rig = Rig()
    rig.document, rig.menu, rig.said, rig.loaded = Document(), Menu(), [], []

    def load(address, page, root, allowed=None):
        rig.loaded.append((address, page.parent, threading.current_thread() is threading.main_thread()))
        if rig.trouble:
            raise rig.trouble
        return page_pictures.PageImage(b"it", 1.0)

    monkeypatch.setattr(page_pictures, "load", load)
    rig.pictures = ChatPictures(rig.document, rig.menu, lambda call: call(), rig.said.append)
    yield rig
    rig.pictures.stop()


def test_a_file_of_the_project_shows_and_a_web_address_waits_for_the_user(chat, tmp_path):
    chat.drawn(tmp_path, "plot.png", WEB)
    chat.wait(lambda: chat.document.given)
    chat.drawn(tmp_path, "plot.png", WEB)
    time.sleep(0.05)
    assert chat.loaded == [("plot.png", tmp_path, False)]

    (item,) = chat.menu.items()
    assert item == "Load the picture from example.org: https://example.org/b.png?a=1&&b=2"
    chat.menu.choose(item.replace("&&", "&"))  # as PRISM tells it
    chat.wait(lambda: (WEB, b"it") in chat.document.given)
    assert chat.said == [f"Loading {WEB}", ""]
    assert chat.menu.items() == []


def test_one_that_does_not_come_says_why_and_may_be_asked_again(chat, tmp_path):
    chat.trouble = ValueError("it is too large")
    chat.drawn(tmp_path, WEB)
    chat.menu.choose(chat.menu.items()[0].replace("&&", "&"))
    chat.wait(lambda: len(chat.said) == 2)
    assert chat.said[1] == f"no picture for {WEB}: it is too large"
    assert len(chat.menu.items()) == 1 and chat.document.given == []


def test_a_long_address_says_how_long_it_is_and_an_insecure_one_is_not_offered(chat, tmp_path):
    chat.drawn(tmp_path, "http://example.org/a.png", "https://example.org/?all=" + "secret" * 50)
    (item,) = chat.menu.items()
    assert item.startswith("Load the picture from example.org: https://example.org/?all=secret") and item.endswith("(325 characters)")


def test_two_addresses_told_alike_are_offered_one_after_the_other(chat, tmp_path):
    one, two = (f"https://example.org/{'a' * 80}{letter}{'b' * 80}" for letter in "xy")
    chat.drawn(tmp_path, one, two)
    (item,) = chat.menu.items()
    chat.menu.choose(item)
    chat.wait(lambda: chat.document.given)
    assert chat.document.given == [(two, b"it")]
    chat.menu.choose(*chat.menu.items())
    chat.wait(lambda: len(chat.document.given) == 2)
    assert chat.document.given[1] == (one, b"it")


def test_a_file_is_read_again_for_another_conversation_and_after_a_turn(chat, tmp_path):
    chat.drawn(tmp_path, "plot.png")
    chat.wait(lambda: len(chat.document.given) == 1)
    chat.drawn(tmp_path / "worktree", "plot.png")
    chat.wait(lambda: len(chat.document.given) == 2)
    chat.pictures.files_changed()
    chat.trouble = FileNotFoundError(2, "gone")
    chat.drawn(tmp_path / "worktree", "plot.png")
    chat.wait(lambda: len(chat.document.given) == 3)
    assert chat.document.given[2] == ("plot.png", None)
    assert [folder for _address, folder, _main in chat.loaded] == [tmp_path, tmp_path / "worktree", tmp_path / "worktree"]


def test_without_a_folder_no_file_is_read(chat):
    chat.drawn(None, "plot.png")
    time.sleep(0.05)
    assert chat.loaded == []


@pytest.mark.parametrize("address", ["%5C%5Chost%5Cshare%5Cx.png", "\\\\host\\share\\x.png", "/%5C%5Chost%5Cshare%5Cx.png"])
def test_the_disk_is_not_asked_for_an_address_before_it_is_checked(chat, tmp_path, monkeypatch, address):
    """On Windows, only asking whether a file of a share is there tells its host who the user is."""
    asked, checked = [], []

    def refuse(given, page, root):
        checked.append(given)
        raise ValueError("it is no file of the project")

    def watched(call):
        def one(path, *args, **how):
            if "host" in str(path):
                asked.append(str(path))
            return call(path, *args, **how)

        return one

    monkeypatch.setattr(page_pictures, "load", _LOAD)
    monkeypatch.setattr(page_pictures, "file_of", refuse)
    for owner, name in ((os, "stat"), (os, "lstat"), (os, "open"), (pathlib.Path, "resolve"), (pathlib.Path, "exists")):
        monkeypatch.setattr(owner, name, watched(getattr(owner, name)))
    chat.drawn(tmp_path, address)
    chat.wait(lambda: chat.document.given)
    assert chat.document.given == [(address, None)] and checked == [address] and asked == []


def test_a_formula_is_drawn_for_the_look_of_the_window(chat):
    formula = address_of("x^2")
    chat.drawn(None, formula, "plot.png")
    chat.wait(lambda: chat.document.given)
    chat.drawn(None, formula)
    chat.pictures.set_light(True)
    chat.wait(lambda: len(chat.document.given) == 2)
    assert chat.document.given[0] != chat.document.given[1] and chat.loaded == []
