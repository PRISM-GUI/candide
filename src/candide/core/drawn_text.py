"""A text as a terminal leaves it: a progress bar goes back over what it wrote, and so do several bars one under another."""

from __future__ import annotations

import re

_LOOK = r"(?:\x1b\[[\d;:]*m)"  # colours take no room
_LETTER = re.compile(rf"{_LOOK}*[^\x1b](?:{_LOOK}+$)?")
_WIDEST = 10_000
_MOVE = re.compile(r"\r+\n|[\n\r\x08]|\x1b\[(\d*)([ABCDGJK])")


class DrawnText:
    """`write` takes what comes, in pieces cut anywhere but inside an escape. simplify: a letter as wide as two is counted as one."""

    def __init__(self):
        self.lines = [""]
        self.size = 0  # characters
        self._row = 0
        self._column: int | None = None  # None: at the end of the line

    @staticmethod
    def moves(text: str) -> bool:
        """Whether it goes anywhere but on."""
        return any(not found[0].endswith("\n") for found in _MOVE.finditer(text))

    def write(self, text: str) -> None:
        at = 0
        for found in _MOVE.finditer(text):
            self._put(text[at : found.start()])
            self._move(found[0][-1], found[1])
            at = found.end()
        self._put(text[at:])

    def kept(self) -> list[str]:
        """Its lines as nbformat has them: each with its end."""
        return [f"{line}\n" for line in self.lines[:-1]] + self.lines[-1:] * bool(self.lines[-1])

    def _put(self, text: str) -> None:
        if not text:
            return
        if self._column is None:
            self._set(self.lines[self._row] + text)
            return
        there, new = _LETTER.findall(self.lines[self._row]), _LETTER.findall(text)
        there += [" "] * (self._column - len(there))
        end = self._column + len(new)
        self._set("".join([*there[: self._column], *new, *there[end:]]))
        self._column = end if end < len(there) else None

    def _set(self, line: str) -> None:
        self.size += len(line) - len(self.lines[self._row])
        self.lines[self._row] = line

    def _move(self, what: str, number: str | None) -> None:
        count = int(number[:4]) if number else 1
        match what:
            case "\n":
                self._next_line()
            case "\r":
                self._column = 0
            case "\x08" | "D":
                self._column = max(self._place() - count, 0)
            case "A":
                self._column, self._row = self._place(), max(self._row - count, 0)
            case "B":
                self._column, self._row = self._place(), min(self._row + count, len(self.lines) - 1)
            case "C":
                self._column = min(self._place() + count, _WIDEST)
            case "G":
                self._column = max(count - 1, 0)
            case "K":
                self._clear_line(int(number[:4]) if number else 0)
            case "J":
                self._clear_below(whole=bool(number and int(number[:4])))

    def _next_line(self) -> None:
        self._row += 1
        self._column = 0
        if self._row == len(self.lines):
            self.lines.append("")
            self.size += 1
            self._column = None

    def _place(self) -> int:
        return len(_LETTER.findall(self.lines[self._row])) if self._column is None else self._column

    def _clear_line(self, which: int) -> None:
        """After the caret (0), before it (1), or all of it (2)."""
        place, letters = self._place(), _LETTER.findall(self.lines[self._row])
        before = letters[:place] if which == 0 else [" "] * place
        self._set("".join(before + (letters[place:] if which == 1 else [])).rstrip(" " if which else ""))
        self._column = place

    def _clear_below(self, whole: bool) -> None:
        if whole:
            self._row, self._column = 0, 0
        self._clear_line(0)
        self.size -= sum(len(line) + 1 for line in self.lines[self._row + 1 :])
        del self.lines[self._row + 1 :]
