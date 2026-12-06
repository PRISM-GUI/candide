"""The console panel: a Python prompt on the kernel, its transcript as lines."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # the kernel imports IPython, which the window loads on first use only
    from candide.kernel import CellResult

# simplify: the transcript keeps its last lines only; a cell printing more loses its start.
MAX_LINES = 5000


Row = tuple[str, str]


def plain_text(rows: list[Row]) -> str:
    return "\n".join(text for text, _tone in rows)


def code_lines(code: str) -> list[Row]:
    first, *rest = code.splitlines() or [""]
    return [(f">>> {first}", "muted")] + [(f"... {line}", "muted") for line in rest]


def output_lines(result: CellResult) -> list[Row]:
    shown, tone = (
        (result.error, "error") if result.error is not None else (result.result, "normal")
    )
    return [
        (line, line_tone)
        for text, line_tone in (
            (result.stdout, "normal"),
            (result.stderr, "normal"),
            (shown or "", tone),
        )
        for line in text.splitlines()
    ]


class History:
    """Lines run before, walked with Up and Down; the line being typed is kept as a draft."""

    def __init__(self) -> None:
        self._entries: list[str] = []
        self._at: int | None = None
        self._draft = ""

    def add(self, code: str) -> None:
        if not self._entries or self._entries[-1] != code:
            self._entries.append(code)
        self._at = None

    def older(self, current: str) -> str:
        if not self._entries:
            return current
        if self._at is None:
            self._draft = current
            self._at = len(self._entries)
        self._at = max(self._at - 1, 0)
        return self._entries[self._at]

    def newer(self) -> str:
        if self._at is None:
            return self._draft
        self._at += 1
        if self._at >= len(self._entries):
            self._at = None
            return self._draft
        return self._entries[self._at]
