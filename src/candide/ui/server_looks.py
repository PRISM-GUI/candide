"""What the language server knows of a whole file, laid on its text: names in the colour of what they are, and hints of
what the code leaves out (types, the names of arguments)."""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import threading
from collections.abc import Callable

from candide.core.code_model import CodeModel, Coloured, Hint
from candide.core.documents import Documents
from candide.core.location import utf16_to_byte

_LOGGER = logging.getLogger(__name__)
_REST_SECONDS = 0.4  # after the last edit
_AGAIN_SECONDS = (1.0, 30.0)  # while the server still reads the project: twice as long each time
_MOST_LETTERS = 1_000_000
_LONGEST_HINT = 40

# Only what the syntax cannot tell: keywords, strings and numbers are coloured already, better than by a server. A variable
# keeps the text's own colour: most names are one.
STYLES = {
    **dict.fromkeys(("namespace", "type", "class", "enum", "interface", "struct", "typeParameter", "concept"), "type"),
    **dict.fromkeys(("function", "method"), "function"),
    **dict.fromkeys(("property", "enumMember"), "property"),
    "parameter": "parameter",
    "macro": "preprocessor",
    "comment": "comment",  # how clangd says that the preprocessor leaves a line out
}


def spans_of(lines: list[str], names: list[Coloured]) -> list[tuple[int, int, int, str]]:
    """As a document takes them: (block, begin, end, style), in bytes."""
    return [
        (name.line, *(utf16_to_byte(lines[name.line], at) for at in name.characters), STYLES[name.kind])
        for name in names
        if name.kind in STYLES and 0 <= name.line < len(lines)
    ]


def hints_of(lines: list[str], hints: list[Hint]) -> list[tuple[int, int, str]]:
    return [
        (hint.at.line, utf16_to_byte(lines[hint.at.line], hint.at.character), _short(hint.text))
        for hint in hints
        if 0 <= hint.at.line < len(lines)
    ]


def _short(text: str) -> str:
    return text if len(text) <= _LONGEST_HINT else f"{text[: _LONGEST_HINT - 1]}…"


class ServerLooks:
    """Called on the window's thread; `post` brings the answers back to it. `rest`: seconds without an edit."""

    def __init__(self, code_model: CodeModel, documents: Documents, post: Callable, rest: float = _REST_SECONDS):
        self._code_model, self._documents, self._post, self._rest = code_model, documents, post, rest
        self._waits: dict[str, threading.Timer] = {}
        self._stopped = False

    def look(self, path: str, document, hints: bool, after: float | None = None) -> None:
        """Soon: a question asked at each letter typed would be answered for texts that are gone."""
        self._ask_in(self._rest if after is None else after, path, document, hints, _AGAIN_SECONDS[0])

    def forget(self, path: str) -> None:
        if (wait := self._waits.pop(path, None)) is not None:
            wait.cancel()

    def stop(self) -> None:
        self._stopped = True
        for path in list(self._waits):
            self.forget(path)

    def _ask_in(self, seconds: float, *question) -> None:
        path = question[0]
        self.forget(path)
        if self._stopped:
            return
        wait = self._waits[path] = threading.Timer(seconds, lambda: self._post(lambda: self._ask(wait, *question)))
        wait.daemon = True
        wait.start()

    def _ask(self, wait: threading.Timer, path: str, document, hints: bool, again: float) -> None:
        now = self._documents.get(path)
        if self._waits.get(path) is not wait or now is None or len(now.text) > _MOST_LETTERS:
            return
        if self._code_model.settling:  # a first answer may miss names of the files it did not read yet
            self._ask_in(again, path, document, hints, min(2 * again, _AGAIN_SECONDS[1]))
        lines = now.text.split("\n")
        asked = [(self._code_model.colours_async(path), spans_of, document.set_semantic_spans)]
        if hints:
            asked.append((self._code_model.hints_async(path, len(lines)), hints_of, document.set_inlay_hints))
        else:
            document.set_inlay_hints([])
        for answer, convert, show in asked:
            answer.add_done_callback(functools.partial(self._answered, path, now.version, lines, convert, show))

    def _answered(self, path: str, version: int, lines: list[str], convert, show, done: concurrent.futures.Future) -> None:
        """On the server's thread: the names of a long file are counted there, not on the window's."""
        try:
            found = convert(lines, done.result())
        except Exception:
            _LOGGER.exception("the language server's answer about %s cannot be shown", path)
            return
        self._post(lambda: self._is_still(path, version) and show(found))

    def _is_still(self, path: str, version: int) -> bool:
        now = self._documents.get(path)
        return now is not None and now.version == version
