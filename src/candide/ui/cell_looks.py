"""What a language server says of a notebook's code, shared out to its cells: for the server they are one text."""

from __future__ import annotations

import bisect
from collections.abc import Callable, Sequence


class CellLooks:
    """In the place of a document in `ServerLooks`. `cells`: each one's first line in the code, in their order, and its document."""

    def __init__(self, cells: Callable[[], list[tuple[int, object]]]):
        self._cells = cells

    def set_semantic_spans(self, spans: Sequence[tuple]) -> None:
        for document, its in self._by_cell(spans):
            document.set_semantic_spans(its)

    def set_inlay_hints(self, hints: Sequence[tuple]) -> None:
        for document, its in self._by_cell(hints):
            document.set_inlay_hints(its)

    def _by_cell(self, found: Sequence[tuple]) -> list[tuple[object, list[tuple]]]:
        cells = self._cells()
        firsts = [first for first, _document in cells]
        parts: list[list[tuple]] = [[] for _ in cells]
        for line, *said in found:
            if (at := bisect.bisect_right(firsts, line) - 1) >= 0:
                parts[at].append((line - firsts[at], *said))
        return [(document, its) for (_first, document), its in zip(cells, parts)]
