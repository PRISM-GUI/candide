import subprocess
import sys
import threading

import pytest

from candide.core import desktop
from candide.core.desktop import Desktop, command


def test_what_an_agent_wrote_stays_text():
    linux = command("--wait", "<a href='x'>done</a>\nand & more", "linux")
    title, text = linux[linux.index("--") + 1 :]
    assert title == "wait"
    assert text == "&lt;a href='x'&gt;done&lt;/a&gt; and &amp; more"
    mac = command("-l JavaScript", '" & (do shell script "x")', "darwin")
    assert mac[3:] == ["l JavaScript", '" & (do shell script "x")']  # arguments, not script
    assert "do shell" not in mac[2]


def test_an_empty_text_and_a_system_without_a_way():
    assert command("Done", "", "linux")[-1] == " "
    assert command("Done", "", "win32") is None


@pytest.fixture
def shows(monkeypatch):
    """What `notify` runs instead of the desktop's own program. Windows and a Mac show a notification themselves, by a notifier no test
    can look into: here it has none, so that the same program is run on every system."""

    monkeypatch.setattr(desktop, "WinNotifier", lambda: None)
    monkeypatch.setattr(desktop.mac_notifier, "made", lambda _state: None)  # its own app, checked by packaging/macos/check_notifier.py

    def use(argv):
        monkeypatch.setattr(desktop, "command", lambda *_texts: argv)

    return use


def _prints(text):
    """A program of every system that writes `text`."""
    return [sys.executable, "-c", f"print({text!r})"]


def test_a_click_is_told_and_a_dismissal_is_not(shows):
    clicked = threading.Event()
    shows(_prints("default"))
    assert Desktop().notify("a", "b", clicked.set)
    assert clicked.wait(5)
    clicked.clear()
    shows(_prints(""))
    Desktop().notify("a", "b", clicked.set)
    assert not clicked.wait(0.5)


def test_close_ends_the_wait_for_a_click(shows, monkeypatch):
    started = threading.Event()
    made = []
    popen = subprocess.Popen

    def spy(*args, **kwargs):
        made.append(popen(*args, **kwargs))
        started.set()
        return made[-1]

    monkeypatch.setattr(desktop.subprocess, "Popen", spy)
    shows([sys.executable, "-c", "import time; time.sleep(60)"])
    here = Desktop()
    here.notify("a", "b", lambda: pytest.fail("not clicked"))
    assert started.wait(5)
    with here._lock:
        pass  # it is in the list once the lock is free
    here.close()
    assert made[0].wait(5) != 0


def test_a_missing_program_shows_nothing(shows):
    shows(["no-such-program-here"])
    assert not Desktop().notify("a", "b", lambda: None)
