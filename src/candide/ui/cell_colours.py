"""The colours of a notebook under review: its code has those of its language, each cell for itself, and its texts none."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

# simplify: PRISM tells the colours of a line by going over those above it, so what follows in a very long cell has none;
# one call for all the lines would lift this.
_MOST_LINES = 60_000  # gone over for one notebook


def colour(document, aside, language: str, code: Iterable[tuple[int, int]] | None) -> None:
    """`code`: the first line of each cell with code, and how many; None: the document is code as a whole. `aside`: a document
    shown nowhere, to read colours in."""
    by_cells = hasattr(document, "set_semantic_spans")
    document.set_language("" if by_cells and code is not None else language)
    if by_cells:
        document.set_semantic_spans(list(_spans(document.text.split("\n"), aside, language, code or ())))


def _spans(lines: list[str], aside, language: str, code: Iterable[tuple[int, int]]) -> Iterator[tuple[int, int, int, str]]:
    aside.set_language(language)
    left = _MOST_LINES
    for first, count in code:
        aside.set_text("\n".join(lines[first : first + count]))
        for line in range(count):
            left -= line + 1
            if left < 0:
                return
            yield from ((first + line, begin, end, style) for begin, end, style in aside.highlighted(line))
