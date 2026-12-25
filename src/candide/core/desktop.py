"""Notifications of the desktop's own, for a user who is in another program."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable

from candide.core import mac_notifier
from candide.core.trust import user_state
from candide.core.win_notifier import Note, WinNotifier

_KEPT_SECONDS = 600  # a click is waited for that long
_LOOK_SECONDS = 0.5
_TEXT = 300
# The texts come as arguments: they are never a part of the script.
_MAC_SCRIPT = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"


def command(title: str, text: str, platform: str) -> list[str] | None:
    """What shows it; None where no program does: Windows is asked itself (`win_notifier`). On a Mac, for when `mac_notifier` could not be made: a
    click then opens Script Editor."""
    title, text = _plain(title), _plain(text)
    if platform == "darwin":
        return ["osascript", "-e", _MAC_SCRIPT, title, text]
    if platform.startswith("linux"):
        # Desktops read the text as markup: an agent's or a stranger's must stay text.
        shown = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return ["notify-send", "--app-name=Candide", "--action=default=Show", "--", title, shown]
    return None


def _plain(text: str) -> str:
    """One line; `osascript` would also read a leading dash as an option."""
    line = "".join(char for char in " ".join(text.split()) if char.isprintable())
    return line[:_TEXT].lstrip("-") or " "


class Desktop:
    """Any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._shown: set[subprocess.Popen] = set()
        self._closed = False
        self._closing = threading.Event()
        self._windows = WinNotifier() if sys.platform == "win32" else None

    def notify(self, title: str, text: str, clicked: Callable[[], None], missed: Callable[[], None] = lambda: None) -> bool:
        """`clicked` runs on another thread when the user clicks it; so does `missed`, when Windows would not show it.
        False: this system shows none."""
        if self._windows is not None:
            self._windows.notify(Note(_plain(title), _plain(text), clicked, missed))
            return True
        argv = command(title, text, sys.platform)
        if argv is None or shutil.which(argv[0]) is None:
            return False
        show = self._show_on_mac if sys.platform == "darwin" else self._show
        threading.Thread(target=show, args=(argv, clicked), name="candide-notify", daemon=True).start()
        return True

    def close(self) -> None:
        """Nobody waits for a click any more."""
        self._closing.set()
        if self._windows is not None:
            self._windows.close()
        with self._lock:
            self._closed = True
            for process in self._shown:
                process.kill()

    def _show_on_mac(self, argv: list[str], clicked: Callable[[], None]) -> None:
        app = mac_notifier.made(user_state())
        if app is None:
            self._show(argv, clicked)
            return
        note = mac_notifier.Note(app, *argv[-2:])
        try:
            note.show()
        except (OSError, subprocess.SubprocessError):
            note.close()
            self._show(argv, clicked)
            return
        until = time.monotonic() + _KEPT_SECONDS
        while not (was := note.clicked()) and time.monotonic() < until and not self._closing.wait(_LOOK_SECONDS):
            pass
        note.close()
        if was:
            clicked()

    def _show(self, argv: list[str], clicked: Callable[[], None]) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                process = subprocess.Popen(
                    argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
                )
            except OSError:
                return
            self._shown.add(process)
        try:
            answer, _ = process.communicate(timeout=_KEPT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            answer, _ = process.communicate()
        with self._lock:
            self._shown.discard(process)
            closed = self._closed
        if answer.strip() == "default" and not closed:
            clicked()
