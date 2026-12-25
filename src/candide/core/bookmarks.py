"""The user's bookmarks: lines to come back to. Each remembers its line's text, and so is found again
when the file was changed elsewhere (a pull, another editor)."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from candide.core.line_marks import LineMarks

_LONGEST = 200  # of a line's text


@dataclass(frozen=True)
class Bookmark:
    id: int = 0
    text: str = ""

    @property
    def kind(self) -> str:
        return "bookmark"


class Bookmarks(LineMarks[Bookmark]):
    def all(self) -> list[tuple[str, int, Bookmark]]:
        """By file, then by line."""
        return [(path, line, each) for path in self.paths() for line, each in self.items(path)]

    def after(self, path: str, line: int, step: int = 1) -> tuple[str, int] | None:
        """The next one (or, with -1, the one before), in this file and then in the others, round to the first."""
        places = [(each_path, each_line) for each_path, each_line, _mark in self.all()]
        if not places:
            return None
        here = path, line
        if step > 0:
            return next((place for place in places if place > here), places[0])
        return next((place for place in reversed(places) if place < here), places[-1])

    def note(self, path: str, lines: list[str]) -> None:
        """What the lines are now: the file was saved, or a bookmark put in it."""
        self._change(path, lambda line, each: (line, dataclasses.replace(each, text=_said(lines, line))))

    def settle(self, path: str, lines: list[str]) -> None:
        """The file is opened: a bookmark whose line reads otherwise goes to the nearest line that reads as it did."""
        self._change(path, lambda line, each: (_nearest(lines, line, each.text), each))

    def _change(self, path: str, changed) -> None:
        with self._lock:
            old = self._marks.get(path, {})
            new = dict(changed(line, each) for line, each in sorted(old.items()))
            if new == old:
                return
            self._store(path, new)
        self._notify(path)

    def _new(self) -> Bookmark:
        return Bookmark(id=next(self._ids))

    def _saved(self, line: int, each: Bookmark) -> dict:
        return {"line": line, "text": each.text}

    def _loaded(self, entries: list[dict]) -> dict[int, Bookmark]:
        return {entry["line"]: dataclasses.replace(self._new(), text=entry["text"][:_LONGEST]) for entry in entries}


def is_valid(entry) -> bool:
    return isinstance(entry, dict) and type(entry.get("line")) is int and entry["line"] >= 0 and isinstance(entry.get("text"), str)


def _said(lines: list[str], line: int) -> str:
    return lines[line].strip()[:_LONGEST] if line < len(lines) else ""


def _nearest(lines: list[str], line: int, text: str) -> int:
    last = max(len(lines) - 1, 0)
    if not text or _said(lines, line) == text:
        return min(line, last)
    same = [number for number in range(len(lines)) if _said(lines, number) == text]
    return min(same, key=lambda number: abs(number - line), default=min(line, last))
