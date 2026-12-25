"""Writes on a thread of its own what it was given last: a slow or dead disk does not hold who gives."""

from __future__ import annotations

import threading
from collections.abc import Callable


class LastWord[T]:
    def __init__(self, write: Callable[[T], None], trouble: Callable[[OSError], None]):
        """`trouble` is called on that thread. What is given while one is written replaces what still waits."""
        self._write, self._trouble = write, trouble
        self._changed = threading.Condition()
        self._waiting: list[T] = []  # none or one
        self._writing = False
        self._closed = False
        threading.Thread(target=self._run, name="candide-writer", daemon=True).start()

    def put(self, what: T) -> None:
        with self._changed:
            self._waiting = [what]
            self._changed.notify_all()

    def close(self, seconds: float) -> bool:
        """Waits that long at most for the last one to be written."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()
            return self._changed.wait_for(lambda: not self._waiting and not self._writing, seconds)

    def _run(self) -> None:
        while (what := self._next()) is not None:
            try:
                self._write(what[0])
            except OSError as error:
                self._trouble(error)
            with self._changed:
                self._writing = False
                self._changed.notify_all()

    def _next(self) -> list[T] | None:
        with self._changed:
            self._changed.wait_for(lambda: self._waiting or self._closed)
            what, self._waiting = self._waiting, []
            self._writing = bool(what)
            return what or None
