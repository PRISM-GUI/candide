"""Notifications of the desktop's own, for a user who is in another program."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from collections.abc import Callable

_KEPT_SECONDS = 600  # a click is waited for that long
_TEXT = 300
# The texts come as arguments: they are never a part of the script.
_MAC_SCRIPT = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"


def command(title: str, text: str, platform: str = sys.platform) -> list[str] | None:
    """What shows it; None where there is no way yet (Windows)."""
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

    def notify(self, title: str, text: str, clicked: Callable[[], None]) -> bool:
        """`clicked` runs on another thread when the user clicks it (Linux). False: this system shows none."""
        argv = command(title, text)
        if argv is None or shutil.which(argv[0]) is None:
            return False
        threading.Thread(target=self._show, args=(argv, clicked), name="candide-notify", daemon=True).start()
        return True

    def close(self) -> None:
        """Nobody waits for a click any more."""
        with self._lock:
            self._closed = True
            for process in self._shown:
                process.kill()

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
