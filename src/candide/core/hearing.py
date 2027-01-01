"""What came from a program or a board since something was said to it, and the wait for an answer in it."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

_KEPT_LINES = 5000
_LOOK_SECONDS = 0.05
_SILENCE_SECONDS = 0.5  # that ends an answer nobody said the end of


@dataclass(frozen=True)
class Heard:
    text: str
    found: bool  # what was waited for, or, when nothing was, that it said something


class Hearing:
    """`came` on any thread, in order; `unfinished` tells the line that has no end yet, such as a prompt."""

    def __init__(self, unfinished: Callable[[], str]):
        self._unfinished = unfinished
        self._lines: list[str] = []
        self._dropped = 0
        self._read = (0, "")  # up to where it was heard: whole lines, and the beginning of the next one

    def came(self, lines: list[str]) -> None:
        self._lines += lines
        if (more := len(self._lines) - _KEPT_LINES) > 0:
            self._dropped += more
            del self._lines[:more]

    def from_now(self) -> None:
        """Forgets what came before."""
        self._read = (self._dropped + len(self._lines), self._unfinished())

    def wait(self, pattern: str, seconds: float, over: Callable[[], bool]) -> Heard:
        """Until `pattern` came, or without one until nothing more comes; until `over`, or `seconds` at most."""
        end, text, changed = time.monotonic() + seconds, "", time.monotonic()
        while True:
            is_over, now = over(), self._since()
            if now != text:
                text, changed = now, time.monotonic()
            found = matches(pattern, text) if pattern else bool(text) and time.monotonic() - changed >= _SILENCE_SECONDS
            if found or is_over or time.monotonic() >= end:
                self.from_now()
                return Heard(text, found or not pattern and bool(text))
            time.sleep(_LOOK_SECONDS)

    def _since(self) -> str:
        line, beginning = self._read
        first, *more = [*self._lines[max(0, line - self._dropped) :], self._unfinished()]
        if line >= self._dropped:  # else it was forgotten; without that beginning it was written again, as a progress bar
            first = first.removeprefix(beginning)
        return "\n".join([first, *more])


def matches(pattern: str, text: str) -> bool:
    """`*` stands for anything within a line. No regular expression: one an agent writes could take for ever."""
    return any(_in_line(pattern.split("*"), line) for line in text.split("\n"))


def _in_line(parts: list[str], line: str) -> bool:
    at = 0
    for part in parts:
        if (found := line.find(part, at)) < 0:
            return False
        at = found + len(part)
    return True
