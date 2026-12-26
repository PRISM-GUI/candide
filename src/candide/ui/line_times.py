"""The share of a profile's time each line of the project took, left of its number in the files shown, as long as the Profile tab is there.
An edit moves them. They take the place of who wrote the lines."""

from __future__ import annotations

import pathlib
from collections import defaultdict

from candide.core.hot_lines import Line
from candide.core.profiles import Profile, amount, is_cell

_LEAST = 0.005  # of the whole: less says nothing of the line


def margin_of(lines: list[Line], profile: Profile) -> list[tuple[int, int, str, str]]:
    """As a document takes them: (line, 1, text, tooltip)."""
    texts: list[tuple[int, int, str, str]] = []
    for each in sorted(lines, key=lambda each: each.line):
        said = f"{each.own / profile.total:.1%}"
        if texts and texts[-1][0] == each.line - 2 and texts[-1][2] == said:
            said += " "  # neighbours that say the same are drawn once, as one commit is
        texts.append((each.line - 1, 1, said, f"{amount(each.own, profile.unit)} of {amount(profile.total, profile.unit)}, with what this line calls outside the project"))
    return texts


class LineTimes:
    """Held by the window, `w`. UI thread only."""

    def __init__(self, window):
        self.w = window
        self._profile: Profile | None = None
        self._lines: dict[str, list[Line]] = {}  # by file, as the window names it
        self._written: dict[str, int] = {}  # when each was last written, as the profile came
        self._shown: set[str] = set()

    def show(self, profile: Profile) -> None:
        self.leave()
        found = defaultdict(list)
        for each in profile.lines:
            if not is_cell(each.path) and each.own >= _LEAST * profile.total:
                found[pathlib.PurePath(each.path).relative_to(self.w.core.workspace.root).as_posix()].append(each)
        self._profile, self._lines = profile, dict(found)
        self._written = {path: self._time_of(path) for path in found}
        for path in found:
            self.look(path)

    def look(self, path: str) -> None:
        """A file is open now: one that was written since has other lines."""
        document = self.w._documents.get(path)
        if self._profile is None or document is None or path not in self._lines or self._time_of(path) != self._written[path]:
            return
        self._shown.add(path)
        self._authors(lambda authors: authors.forget(path))
        document.set_margin_texts(margin_of(self._lines[path], self._profile))

    def has(self, path: str) -> bool:
        return path in self._shown

    def closed(self, paths: set[str]) -> None:
        self._shown -= paths

    def leave(self) -> None:
        """The Profile tab was closed."""
        shown, self._shown, self._profile, self._lines = self._shown, set(), None, {}
        for path in shown:
            if (document := self.w._documents.get(path)) is not None:
                document.set_margin_texts([])
        if self.w._path in shown:
            self._authors(lambda authors: authors.look(self.w._path))

    def _authors(self, act) -> None:
        if self.w._git.git is not None:
            act(self.w._git.authors)

    def _time_of(self, path: str) -> int:
        try:
            return (self.w.core.workspace.root / path).stat().st_mtime_ns
        except OSError:
            return 0
