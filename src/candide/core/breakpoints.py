"""Breakpoints per file: 0-based lines, as the editor counts them. Observers hear a file's new
lines after each change; any thread."""

import logging
from collections.abc import Callable

_LOGGER = logging.getLogger(__name__)


class Breakpoints:
    def __init__(self) -> None:
        self._lines: dict[str, frozenset[int]] = {}
        self._observers: list[Callable[[str, list[int]], None]] = []

    def lines(self, path: str) -> list[int]:
        return sorted(self._lines.get(path, ()))

    def paths(self) -> list[str]:
        return sorted(self._lines)

    def toggle(self, path: str, line: int) -> bool:
        """Adds the breakpoint, or removes it when there; True when it is there now."""
        current = self._lines.get(path, frozenset())
        self.set_lines(path, current ^ {line})
        return line in self._lines.get(path, ())

    def set_lines(self, path: str, lines) -> None:
        new = frozenset(lines)
        if new == self._lines.get(path, frozenset()):
            return
        if new:
            self._lines[path] = new
        else:
            del self._lines[path]
        for callback in list(self._observers):
            try:
                callback(path, sorted(new))
            except Exception:
                _LOGGER.exception("breakpoint observer failed")

    def observe(self, callback: Callable[[str, list[int]], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe
