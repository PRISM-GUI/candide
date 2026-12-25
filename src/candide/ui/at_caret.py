"""What the language server says of the place the caret is at: what the call around it takes, while it is typed, and the
other uses of the name it rests on."""

from __future__ import annotations

import threading
from collections.abc import Callable

from candide.core.calls import OpenCall, name_at, open_call
from candide.core.code_model import CodeModel, Signature
from candide.core.location import Range
from candide.ui.editor_lsp import answer_of, byte_position, line_of, location_at

_REST_SECONDS = 0.25


class AtCaret:
    """Called on the window's thread; `post` brings an answer back to it."""

    def __init__(self, code_model: CodeModel, post: Callable[[Callable[[], None]], None], rest: float = _REST_SECONDS):
        self._code_model, self._post, self._rest = code_model, post, rest
        self._text = ""
        self._asked_call = 0  # an answer to an older question is dropped
        self._asked_uses = 0
        self._waits = False  # for what the call takes
        self._resting: threading.Timer | None = None

    def moved(self, path: str, document, names: bool = True) -> None:
        """The caret of the document shown moved, by an edit or not. Without `names`, the uses of one are not lit."""
        text, (block, byte) = document.text, document.caret
        typed, self._text = text != self._text, text
        self._look_at_call(path, document, text, block, byte, typed)
        if names:
            self._look_at_name(path, document, text, block, byte, typed)
        else:
            self._forget_name()

    def left(self) -> None:
        """Another document is shown, or none."""
        self._text = ""
        self._asked_call += 1
        self._waits = False
        self._forget_name()

    def _forget_name(self) -> None:
        self._asked_uses += 1
        if self._resting is not None:
            self._resting.cancel()

    def say_call(self, path: str, document) -> bool:
        """Asked by the user. False when the caret is in no call."""
        text, (block, byte) = document.text, document.caret
        call = _call_at(text, block, byte)
        if call is not None:
            self._ask_call(path, document, text, block, byte, call)
        return call is not None

    def _look_at_call(self, path, document, text: str, block: int, byte: int, typed: bool) -> None:
        shown = self._waits or document.call_hint is not None
        begins = typed and line_of(text, block).encode()[:byte].rstrip()[-1:] in (b"(", b",")
        if not shown and not begins:
            return
        call = _call_at(text, block, byte)
        if call is not None:
            self._ask_call(path, document, text, block, byte, call)
            return
        self._asked_call += 1
        self._waits = False
        document.end_call_hint()

    def _ask_call(self, path, document, text: str, block: int, byte: int, call: OpenCall) -> None:
        self._asked_call += 1
        self._waits, asked = True, self._asked_call
        at = call.line, len(line_of(text, call.line)[: call.column].encode())

        def answered(signature: Signature | None) -> None:
            if asked != self._asked_call:
                return
            self._waits = False
            if signature is None:
                document.end_call_hint()
            else:
                said, lit = _shown(signature, call.name)
                document.set_call_hint(at, said, lit, signature.note)

        self._ask(self._code_model.signature_async(location_at(path, text, block, byte)), answered)

    def _look_at_name(self, path, document, text: str, block: int, byte: int, typed: bool) -> None:
        if not typed and any(line == block and begin <= byte <= end for line, begin, end in document.uses):
            return
        self._forget_name()
        asked = self._asked_uses
        document.set_uses([])
        line = line_of(text, block)
        if not name_at(line, len(line.encode()[:byte].decode("utf-8", "ignore"))):
            return

        def answered(uses: list[Range] | None) -> None:
            if asked == self._asked_uses:
                document.set_uses(_lit(text, uses or []))

        def rested() -> None:
            if asked == self._asked_uses:
                self._ask(self._code_model.uses_async(location_at(path, text, block, byte)), answered)

        self._resting = threading.Timer(self._rest, lambda: self._post(rested))
        self._resting.daemon = True
        self._resting.start()

    def _ask(self, future, answered: Callable) -> None:
        future.add_done_callback(lambda done: self._post(lambda: answered(answer_of(done))))


def _call_at(text: str, block: int, byte: int) -> OpenCall | None:
    lines = text.split("\n")
    column = len(line_of(text, block).encode()[:byte].decode("utf-8", "ignore"))
    return open_call(lines, block, column)


def _shown(signature: Signature, name: str) -> tuple[str, tuple[int, int]]:
    """Its text and the argument typed now, in bytes. Some servers leave the name out."""
    begins = name if signature.text.startswith("(") else ""
    before = [len(begins.encode()) + len(signature.text[:column].encode()) for column in signature.lit]
    return begins + signature.text, (before[0], before[1])


def _lit(text: str, uses: list[Range]) -> list[tuple[int, int, int]]:
    """Nothing when the name is used once: there is nowhere else to look."""
    if len(uses) < 2:
        return []
    return [(use.start.line, byte_position(text, use.start)[1], byte_position(text, use.end)[1]) for use in uses if use.start.line == use.end.line]
