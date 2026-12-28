"""Who wrote each line of the files shown, and when, left of the line numbers; a click opens the commit in the History tab."""

from __future__ import annotations

import itertools
import time

from candide.core.ago import ago
from candide.plugins.git import Git
from candide.plugins.git_blame import MOST_BYTES, Blamed, GitBlame

_LONGEST = 30  # letters


def margin_of(lines: list[Blamed], now: float) -> list[tuple[int, int, str, str]]:
    """As a document takes them: (first line, how many, text, tooltip), the commit last in the tooltip. What is not committed yet has none."""
    texts = []
    for commit, group in itertools.groupby(lines, key=lambda line: line.sha):
        same = list(group)
        if commit:
            first = same[0]
            said = f"{first.author}, {ago(first.time, now)}"
            texts.append((first.line - 1, len(same), said, f"{first.subject}\n{said}\n{commit[:12]}"))
    return texts


class AuthorsMargin:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._git = GitBlame(Git(side.root))
        self._on = window.core.settings.current.line_authors
        self._shown: dict[str, str] = {}  # path -> the last commit then

    def toggle(self) -> None:
        self.w.core.settings.set("line_authors", not self._on)

    def settings_changed(self) -> None:
        if self._on == (wanted := self.w.core.settings.current.line_authors):
            return
        self._on = wanted
        if self._on:
            self.look(self.w._path)
            return
        self._git.cancel()
        for path in self._shown:
            if (document := self.w._documents.get(path)) is not None:
                document.set_margin_texts([])
        self._shown.clear()

    def look(self, path: str | None) -> None:
        """A file is shown, or something was committed. An edit moves what is there, so nothing is asked then. Nor in a
        folder that is not trusted: git would run the programs its configuration names."""
        document = self.w._documents.get(path) if path else None
        commit = self._side.log.now
        if self._skip(path, document) or self._side.git is None or path in self.w._library or self._shown.get(path) == commit:
            return
        text = document.text
        if len(text) > MOST_BYTES:
            self.w.status.value = "This file is too long to ask git who wrote each line"
            return
        answer = self._git.whole(path, text)
        answer.add_done_callback(lambda done: self.w._post(lambda: self._answered(path, text, commit, done)))

    def forget(self, path: str) -> None:
        """Something else took the column of this file."""
        self._shown.pop(path, None)

    def clicked(self, path: str, block: int) -> None:
        for first, count, _text, tooltip in self.w._documents[path].margin_texts:
            if first <= block < first + count:
                self._side.log.show_commit(tooltip.rsplit("\n", 1)[1])

    def stop(self) -> None:
        self._git.stop()

    def _skip(self, path: str | None, document) -> bool:
        """Nothing to ask: not shown, no file, or a folder that is not trusted."""
        return not self._on or document is None or self.w._profile.lines.has(path)

    def _answered(self, path: str, text: str, commit: str, done) -> None:
        document = self.w._documents.get(path)
        if self._skip(path, document) or done.cancelled() or done.exception() is not None or done.result() is None:
            return
        if document.text != text:  # edited meanwhile: the lines are others
            self.look(path)
            return
        self._shown[path] = commit
        document.set_margin_texts(margin_of(done.result(), time.time()), _LONGEST)
