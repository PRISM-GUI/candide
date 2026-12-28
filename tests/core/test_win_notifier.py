"""Windows' notifications: the logic with a stand-in for the icon, on every system, and the real icon on Windows."""

import ctypes
import queue
import sys
import threading
import time

import pytest

from candide.core import win_notifier
from candide.core.desktop import Desktop
from candide.core.win_notifier import Note, WinNotifier


class FakeIcon:
    def __init__(self, takes: bool = True):
        self.takes, self.click = takes, threading.Event()
        self.said: queue.Queue = queue.Queue()
        self.threads = {threading.get_ident()}

    def show(self, title, text):
        self._say(("show", title, text))
        return self.takes

    def clicked(self, seconds):
        self.threads.add(threading.get_ident())
        return self.click.wait(min(seconds, 0.01))

    def hide(self):
        self._say("hide")

    def close(self):
        self._say("close")

    def _say(self, what):
        self.threads.add(threading.get_ident())
        self.said.put(what)

    def next(self):
        return self.said.get(timeout=5)


def _note(title="t", clicked=lambda: None, missed=lambda: None):
    return Note(title, "text", clicked, missed)


@pytest.fixture
def shown():
    """A notifier and the icon its thread makes."""
    made: queue.Queue = queue.Queue()

    def make():
        made.put(icon := FakeIcon())
        return icon

    notifier = WinNotifier(make)
    yield notifier, lambda: made.get(timeout=5)
    notifier.close()


def test_a_click_is_told_once_and_the_icon_goes(shown):
    notifier, icon_of = shown
    clicked = threading.Event()
    notifier.notify(_note(clicked=clicked.set))
    icon = icon_of()
    assert icon.next() == ("show", "t", "text")
    assert not clicked.is_set()
    icon.click.set()
    assert clicked.wait(5) and icon.next() == "hide"
    assert len(icon.threads) == 1  # Windows wants the thread that made it


def test_a_newer_one_takes_its_place_and_gets_the_click(shown):
    notifier, icon_of = shown
    clicked: queue.Queue = queue.Queue()
    notifier.notify(_note("first", clicked=lambda: clicked.put("first")))
    icon = icon_of()
    assert icon.next()[1] == "first"
    notifier.notify(_note("second", clicked=lambda: clicked.put("second")))
    assert icon.next()[1] == "second"  # without going in between
    icon.click.set()
    assert clicked.get(timeout=5) == "second" and icon.next() == "hide"
    icon.click.clear()
    notifier.notify(_note("third"))
    assert icon.next()[1] == "third"  # and the icon serves again


def test_an_old_one_goes(shown, monkeypatch):
    monkeypatch.setattr(win_notifier, "_KEPT_SECONDS", 0.05)
    notifier, icon_of = shown
    notifier.notify(_note(clicked=lambda: pytest.fail("not clicked")))
    icon = icon_of()
    assert [icon.next(), icon.next()] == [("show", "t", "text"), "hide"]


def test_a_clicked_that_fails_does_not_stop_the_notes(shown):
    notifier, icon_of = shown
    notifier.notify(_note("first", clicked=lambda: 1 / 0))
    icon = icon_of()
    assert icon.next()[1] == "first"
    icon.click.set()
    assert icon.next() == "hide"
    notifier.notify(_note("second"))
    assert icon.next()[1] == "second"


def test_closing_takes_the_icon_away_and_nothing_is_shown_after(shown):
    notifier, icon_of = shown
    notifier.notify(_note())
    icon = icon_of()
    icon.next()
    notifier.close()
    said = []
    while not icon.said.empty():
        said.append(icon.said.get())
    assert said[-1] == "close"
    notifier.notify(_note("late"))
    assert icon.said.empty()


def test_what_windows_does_not_take_is_missed():
    missed: queue.Queue = queue.Queue()
    refusing = WinNotifier(lambda: FakeIcon(takes=False))
    refusing.notify(_note(missed=lambda: missed.put(1)))
    assert missed.get(timeout=5) == 1
    refusing.close()

    def cannot():
        raise OSError("no window")

    without = WinNotifier(cannot)
    for number in (2, 3):
        without.notify(_note(missed=lambda number=number: missed.put(number)))
        assert missed.get(timeout=5) == number
    without.close()


def test_the_desktop_gives_it_plain_text_and_the_way_to_call_the_user_otherwise():
    icon = FakeIcon(takes=False)
    here, missed = Desktop(), threading.Event()
    here._windows = WinNotifier(lambda: icon)
    assert here.notify("--Done\n", "a\tb", lambda: None, missed.set)
    assert icon.next() == ("show", "Done", "a b") and missed.wait(5)
    here.close()
    assert not here._windows._thread.is_alive()


def _text(field):
    return bytes(field).decode("utf-16-le").partition("\0")[0]


def test_a_text_is_cut_to_what_fits_and_never_in_a_character():
    field = (ctypes.c_uint16 * 6)()
    win_notifier.put_text(field, "a longer one")
    assert _text(field) == "a lon" and field[5] == 0
    win_notifier.put_text(field, "abcd\U0001f600")  # two units, where one is left
    assert _text(field) == "abcd"
    win_notifier.put_text(field, "é")
    assert _text(field) == "é" and field[1] == 0


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason="the sizes of 64 bits")
def test_the_structures_have_the_sizes_windows_checks():
    assert ctypes.sizeof(win_notifier._IconData) == 976
    assert win_notifier._IconData.info_title.offset == 820 and win_notifier._IconData.balloon_icon.offset == 968
    assert ctypes.sizeof(win_notifier._Message) == 48


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own icon")
def test_the_real_icon_hears_a_click():
    icon = win_notifier.TrayIcon()
    try:
        icon.show("Candide", "A test of its notifications")  # False on a machine without a taskbar: not checked
        assert not icon.clicked(0.05)
        icon._user32.PostMessageW(ctypes.c_void_p(icon._window), win_notifier._ICON_SAYS, None, ctypes.c_void_p(win_notifier._NOTE_CLICKED))
        until = time.monotonic() + 5
        while not (heard := icon.clicked(0.05)) and time.monotonic() < until:
            pass
        assert heard
    finally:
        icon.close()
