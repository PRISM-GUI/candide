"""What the code editor asks the language server: positions, marks and cached answers.

PRISM speaks (block, UTF-8 byte); the language server speaks (line, UTF-16 unit).
"""

import functools
import logging
import os
import pathlib
from collections.abc import Callable

from candide.core.code_model import CodeModel, Completion
from candide.core.documents import Documents
from candide.core.facts import Fact
from candide.core.location import (
    Location,
    Position,
    Range,
    byte_to_utf16,
    utf16_to_byte,
)

_LOGGER = logging.getLogger(__name__)
_WORST_LAST = ("info", "warning", "error")
_KINDS = {"error": "error", "warning": "warning"}


def answer_of(future):
    """A language server's answer, or None when it failed (logged)."""
    try:
        return future.result()
    except Exception:
        _LOGGER.exception("the language server did not answer")
        return None


@functools.lru_cache(maxsize=4)
def lines_of(text: str) -> list[str]:
    """Kept: each mark and place of a text asks for its line."""
    return text.split("\n")


def line_of(text: str, line: int) -> str:
    lines = lines_of(text)
    return lines[line] if 0 <= line < len(lines) else ""


def location_at(path: str, text: str, block: int, byte: int) -> Location:
    at = Position(block, byte_to_utf16(line_of(text, block), byte))
    return Location(path, Range(at, at))


def byte_position(text: str, position: Position) -> tuple[int, int]:
    return position.line, utf16_to_byte(
        line_of(text, position.line), position.character
    )


def mark_kind(severity: str) -> str:
    return _KINDS.get(severity, "info")


def _mark(text: str, fact: Fact) -> tuple[int, int, int, str, str]:
    start = fact.location.range.start
    end = fact.location.range.end
    line = line_of(text, start.line)
    # A PRISM mark lives in one block, so a range over several lines is cut at the first.
    stop = (
        end.character if end.line == start.line else len(line.encode("utf-16-le")) // 2
    )
    severity = (fact.data or {}).get("severity", "")
    return (
        start.line,
        utf16_to_byte(line, start.character),
        utf16_to_byte(line, stop),
        mark_kind(severity),
        fact.message,
    )


def marks_of(text: str, facts: list[Fact]) -> list[tuple[int, int, int, str, str]]:
    """The worst last: where two are at one place, the editor shows that one."""
    return sorted((_mark(text, fact) for fact in facts), key=lambda mark: _WORST_LAST.index(mark[3]))


def completion_items(completions: list[Completion]) -> list[tuple[str, str, str, bool]]:
    return [(item.label, item.insert or item.label, item.detail, item.snippet) for item in completions]


def is_outside(path: str) -> bool:
    """The language server names a file outside the workspace by its absolute path, or by one
    climbing out of it ("../etc/x" from a URI like file:///project/../etc/x)."""
    if pathlib.PurePath(path).is_absolute():
        return True
    return os.path.normpath(path).split(os.sep)[0] == os.pardir


class _Answers:
    """Answers by position, for an editor that must be answered at once."""

    def __init__(self, default):
        self.default = default
        self._values: dict[tuple, object] = {}
        self._asked: set[tuple] = set()

    def get(self, key: tuple, ask: Callable[[], None]):
        if key in self._values:
            return self._values[key]
        if key not in self._asked:
            self._asked.add(key)
            ask()
        return self.default

    def store(self, key: tuple, value) -> None:
        self._asked.discard(key)
        self._values[key] = value

    def clear(self) -> None:
        self._values.clear()
        self._asked.clear()


class EditorLsp:
    """Hover and completion for the editor, from the code model's asynchronous answers.

    Called on the logic thread. `post(fn)` runs fn on the logic thread; answers arrive
    through it, since a future resolves on the language server's thread.
    """

    def __init__(
        self,
        code_model: CodeModel,
        documents: Documents,
        post: Callable[[Callable[[], None]], None],
    ):
        self._code_model = code_model
        self._documents = documents
        self._post = post
        self._hovers = _Answers(None)
        self._completions = _Answers([])

    def hover(self, path: str, document, block: int, byte: int) -> str | None:
        return self._answer(
            self._hovers,
            self._code_model.hover_async,
            lambda value: value,
            document.refresh_hover,
            path,
            block,
            byte,
        )

    def completions(
        self, path: str, document, block: int, byte: int
    ) -> list[tuple[str, str, str, bool]]:
        return self._answer(
            self._completions,
            self._code_model.completions_async,
            completion_items,
            document.refresh_completion,
            path,
            block,
            byte,
        )

    def forget(self) -> None:
        self._hovers.clear()
        self._completions.clear()

    def _answer(self, answers, request, convert, refresh, path, block, byte):
        current = self._documents.get(path)
        if current is None:
            return answers.default
        location = location_at(path, current.text, block, byte)
        start = location.range.start
        key = (path, current.version, start.line, start.character)

        def ask() -> None:
            request(location).add_done_callback(
                lambda future: self._post(
                    lambda: self._answered(answers, key, future, convert, refresh)
                )
            )

        return answers.get(key, ask)

    def _answered(self, answers, key, future, convert, refresh) -> None:
        try:
            value = convert(future.result())
        except Exception:
            _LOGGER.exception("the language server did not answer")
            value = answers.default
        answers.store(key, value)
        refresh()
