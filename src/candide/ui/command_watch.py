"""Tells when a command the user ran in a terminal has ended."""

from __future__ import annotations

import threading
from collections.abc import Callable

_SECONDS = 0.3


class CommandWatch:
    """`busy()` says whether a command runs, None once the terminal is closed. `ended` is called each time one ends.
    Both run where `post` runs what it is given. simplify: a command shorter than a third of a second is missed."""

    def __init__(self, post: Callable, busy: Callable[[], bool | None], ended: Callable[[], None]):
        self._post, self._busy, self._ended = post, busy, ended
        self._was_busy = False
        self._over = threading.Event()
        threading.Thread(target=self._tick, name="candide-command-watch", daemon=True).start()

    def stop(self) -> None:
        self._over.set()

    def _tick(self) -> None:
        while not self._over.wait(_SECONDS):
            self._post(self.look)

    def look(self) -> None:
        now = self._busy()
        if now is None:
            self.stop()
        elif not self._over.is_set():
            ended, self._was_busy = self._was_busy and not now, now
            if ended:
                self._ended()
