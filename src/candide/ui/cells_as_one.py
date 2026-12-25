"""The code cells of a notebook as one document, the caret in one of them: what `AtCaret` asks and shows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class CellsAsOne:
    """Lines are counted in `text`; `documents` are the cells' own, by the line each begins at."""

    text: str
    documents: Mapping[int, object]
    first: int  # of the cell the caret is in

    @property
    def _here(self):
        return self.documents[self.first]

    @property
    def caret(self) -> tuple[int, int]:
        line, byte = self._here.caret
        return self.first + line, byte

    @property
    def call_hint(self):
        return self._here.call_hint

    def set_call_hint(self, at: tuple[int, int], *said) -> None:
        self._here.set_call_hint((at[0] - self.first, at[1]), *said)

    def end_call_hint(self) -> None:
        self._here.end_call_hint()

    @property
    def uses(self) -> list[tuple[int, int, int]]:
        return [(first + line, begin, end) for first, document in self.documents.items() for line, begin, end in document.uses]

    def set_uses(self, uses: list[tuple[int, int, int]]) -> None:
        firsts = sorted(self.documents)
        for first, following in zip(firsts, [*firsts[1:], None]):
            self.documents[first].set_uses([
                (line - first, begin, end) for line, begin, end in uses if line >= first and (following is None or line < following)
            ])
