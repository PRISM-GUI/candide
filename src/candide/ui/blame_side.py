"""Who wrote the caret's line, dimmed in the status bar; a click opens its commit in the History tab."""

from __future__ import annotations

import threading
import time

from candide.core.ago import ago
from candide.plugins.git import Git
from candide.plugins.git_blame import MOST_BYTES, Blamed, GitBlame

_PAUSE = 0.4  # after the caret's last move
_LONGEST = 60  # letters of a commit's subject
YOURS = "You, not committed yet"


def said(blamed: Blamed, now: float) -> str:
    if not blamed.sha:
        return YOURS
    subject = blamed.subject if len(blamed.subject) <= _LONGEST else f"{blamed.subject[: _LONGEST - 1]}…"
    return f"{blamed.author}, {ago(blamed.time, now)}: {subject}"


class BlameSide:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._git = GitBlame(Git(side.root))
        self._timer: threading.Timer | None = None
        self._place: tuple[str, int] | None = None  # the line that is asked about, or shown
        self._commit = ""
        window.bl_line.observe(lambda _clicks: self.open_commit())

    def caret_moved(self, path: str | None) -> None:
        """`path`: the file with the caret; None: there is none."""
        self._leave()
        document = self.w._documents.get(path) if path else None
        place = (path, document.caret[0] + 1) if document is not None and path not in self.w._library else None
        if place != self._place:
            self._show(None)  # it was about another line
        self._place = place
        if place is not None and self._side.git is not None:
            self._timer = threading.Timer(_PAUSE, lambda: self.w._post(lambda: self._ask(place)))
            self._timer.daemon = True
            self._timer.start()

    def open_commit(self) -> None:
        if self._commit:
            self._side.log.show_commit(self._commit)
        else:
            self.w.status.value = "This line is in no commit yet, or git does not know it"

    def stop(self) -> None:
        self._leave()
        self._git.stop()

    def _leave(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._git.cancel()

    def _ask(self, place: tuple[str, int]) -> None:
        path, line = place
        document = self.w._documents.get(path)
        if place != self._place or document is None or self._side._stopped.is_set():
            return
        text = document.text
        if len(text) <= MOST_BYTES:
            answer = self._git.line(path, text, line, self._side.log.now)
            answer.add_done_callback(lambda done: self.w._post(lambda: self._answered(place, done)))

    def _answered(self, place: tuple[str, int], done) -> None:
        if place == self._place and not done.cancelled() and done.exception() is None and done.result() is not None:
            self._show(done.result())

    def _show(self, blamed: Blamed | None) -> None:
        w = self.w
        self._commit = blamed.sha if blamed else ""
        w.bl_line.text = said(blamed, time.time()) if blamed else ""
        w.bl_there.value = blamed is not None
