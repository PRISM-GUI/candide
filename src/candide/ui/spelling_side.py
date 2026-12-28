"""Misspelt words, underlined while one types, corrected from Quick Fix, or listed for the whole project in the Search panel. Held
by the window, `w`. UI thread, but where it is said."""

from __future__ import annotations

import functools
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from candide.core.code_model import TextEdit
from candide.core.location import Position, Range, byte_to_utf16
from candide.core.spelling import Misspelt, moved
from candide.ui.offers import Offer
from candide.ui.search import Hit

_LOGGER = logging.getLogger(__name__)
_REST_SECONDS = 0.5  # after the last edit
_MOST_LETTERS = 1_000_000
_LONGEST_LINE = 1000  # letters: a longer one was written by a program
_OFFER = "Misspelt words are found by typos, a small free program. Candide can install it for itself, from PyPI"


class SpellingSide:
    def __init__(self, window):
        self.w = window
        self._found: dict[str, tuple[list[str], list[Misspelt]]] = {}  # by path: the lines looked at, and what was found
        self._waits: dict[str, threading.Timer] = {}
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-spelling")

    @property
    def _on(self) -> bool:
        return self.w.core.settings.current.spelling and self.w.core.spelling is not None

    def close(self) -> None:
        for path in list(self._waits):
            self.forget(path)
        self._worker.shutdown(wait=False, cancel_futures=True)

    def forget(self, path: str) -> None:
        self._found.pop(path, None)
        if (wait := self._waits.pop(path, None)) is not None:
            wait.cancel()

    # Under the words

    def look(self, path: str) -> None:
        """Soon: not at each letter."""
        if (wait := self._waits.pop(path, None)) is not None:
            wait.cancel()
        if not self._on:
            if self._found.pop(path, None) is not None:
                self.w._marks.show_marks(path)
            return
        wait = self._waits[path] = threading.Timer(_REST_SECONDS, lambda: self.w._post(lambda: self._ask(path, wait)))
        wait.daemon = True
        wait.start()

    def _ask(self, path: str, wait: threading.Timer) -> None:
        document = self.w._documents.get(path)
        if self._waits.get(path) is not wait or document is None or not self._on:
            return
        text = document.text
        if len(text) <= _MOST_LETTERS and self.w.core.spelling.is_there:
            self._then(lambda: self.w.core.spelling.of_text(text), lambda found: self._show(path, text, found))

    def _show(self, path: str, text: str, found: list[Misspelt]) -> None:
        if path in self.w._documents and self._on:
            self._found[path] = text.split("\n"), found
            self.w._marks.show_marks(path)

    def marks(self, path: str, text: str) -> list[tuple[int, int, int, str, str]]:
        """As a document takes them; those of the lines typed in since wait for the next look."""
        return [(each.line, each.begin, each.end, "info", _said(each)) for each in self._now(path, text)]

    def _now(self, path: str, text: str) -> list[Misspelt]:
        if path not in self._found:
            return []
        lines, found = self._found[path]
        return moved(found, lines, text.split("\n"))

    # Putting it right

    def fixes(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        """For Quick Fix, when the caret is at a misspelt word."""
        document = self.w._documents.get(path)
        if document is None:
            return []
        line, byte = document.caret
        here = next((each for each in self._now(path, document.text) if each.line == line and each.begin <= byte <= each.end), None)
        if here is None:
            return []
        changes = [(f"Change it to \u201c{word}\u201d", functools.partial(self._change, path, here, word)) for word in here.instead]
        return [*changes, (f"\u201c{here.word}\u201d is right in this project", functools.partial(self._accept, here.word))]

    def _change(self, path: str, wrong: Misspelt, right: str) -> None:
        text = self.w._documents[path].text
        if wrong not in self._now(path, text):
            return
        line = text.split("\n")[wrong.line]
        begin, end = (Position(wrong.line, byte_to_utf16(line, at)) for at in (wrong.begin, wrong.end))
        self.w._changing.apply_edits(path, [TextEdit(path, Range(begin, end), right)])

    def _accept(self, word: str) -> None:
        self.w._run_command("spelling.accept", word=word).add_done_callback(lambda _done: self.w._post(self._accepted))

    def _accepted(self) -> None:
        for path, (lines, found) in list(self._found.items()):
            self._found[path] = lines, self.w.core.spelling.still_wrong(found)
            self.w._marks.show_marks(path)

    # In the whole project

    def list_all(self) -> None:
        w = self.w
        if w.core.spelling is None or not self._has_program():
            return
        w.status.value = "Looking for misspelt words\u2026"
        try:
            w._tabs.save_edited()  # it reads the disk
        except OSError as error:
            w.status.value = str(error)
            return
        self._then(self._places, self._show_places)

    def _places(self) -> list[Hit]:  # worker thread
        core = self.w.core
        found = []
        for path, words in core.spelling.of_project().items():
            lines = (core.runner.read_text(core.workspace.root / path) or "").split("\n")
            found += [
                Hit(path, each.line, each.begin, lines[each.line], said=f"{each.word} \u2192 {', '.join(each.instead) or '?'}    ")
                for each in words
                if each.line < len(lines) and len(lines[each.line]) <= _LONGEST_LINE
            ]
        return found

    def _show_places(self, places: list[Hit]) -> None:
        self.w.status.value = f"{len(places)} misspelt words" if places else "No misspelt word"
        if places:
            self.w._search.show_places(places, "Quick Fix (Ctrl+.) corrects a word, or keeps it as right in this project")
            self.w._reveal_panel("search")

    # The program

    def switched(self) -> None:
        """The user asks for the underlines, or no longer."""
        on = not self.w.core.settings.current.spelling
        self.w.core.settings.set("spelling", on)

    def wanted(self) -> None:
        """The setting changed: the program may be missing."""
        if self._on:
            self._has_program()
        else:
            self.w._offers.withdraw("spelling")

    def _has_program(self) -> bool:
        if self.w.core.spelling.is_there:
            return True
        self.w._offers.make(Offer("spelling", _OFFER, "Install", self._install, "Not now", kept=False, first=True))
        return False

    def _install(self) -> None:
        self.w._run_command("spelling.install", worker=self.w._installer).add_done_callback(lambda _done: self.w._post(self._installed))

    def _installed(self) -> None:
        for path in self.w._documents:
            self.w._look_again(path)

    def _then(self, work: Callable, act: Callable) -> None:
        self._worker.submit(work).add_done_callback(lambda done: self.w._post(lambda: self._done(done, act)))

    def _done(self, done: Future, act: Callable) -> None:
        if done.cancelled():
            return
        if (error := done.exception()) is not None:
            _LOGGER.error("misspelt words were not looked for", exc_info=error)
            self.w.status.value = f"Misspelt words: {error}"
            return
        act(done.result())


def _said(wrong: Misspelt) -> str:
    return f"Misspelt? {', '.join(wrong.instead)}" if wrong.instead else "Not a word of this project"
