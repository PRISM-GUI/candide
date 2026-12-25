"""The next larger thing round a selection, by the text alone: a word, what is between quotes or brackets, a line, a
paragraph, what is indented together, the whole text. Offsets count characters."""

from __future__ import annotations

import re
from collections.abc import Iterator

_WORD = re.compile(r"\w+")
_TOKEN = re.compile(
    r"""(?P<quoted>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\\n])*`)|(?P<open>[(\[{])|(?P<close>[)\]}])"""
)
_OPENS = {")": "(", "]": "[", "}": "{"}
# simplify: brackets further away are not seen, nor is a language's own way of writing texts and comments (a lone
# quote pairs with the next one of its line); a language server that answers selectionRange knows better.
_REACH = 100_000

Span = tuple[int, int]


def wider(text: str, start: int, end: int) -> Span | None:
    """The smallest thing that holds the selection and is larger; None when it is all selected."""
    found = [*_words(text, start, end), *_enclosed(text, start, end), *_lines(text, start, end), (0, len(text))]
    larger = [span for span in found if holds(span, (start, end))]
    return min(larger, key=lambda span: span[1] - span[0], default=None)


def holds(outer, inner) -> bool:
    """Whether `outer` holds `inner` and more."""
    return outer != inner and outer[0] <= inner[0] and inner[1] <= outer[1]


def _words(text: str, start: int, end: int) -> Iterator[Span]:
    line_start, line_end = _line_of(text, start, end)
    yield from (match.span() for match in _WORD.finditer(text, line_start, line_end))


def _enclosed(text: str, start: int, end: int) -> Iterator[Span]:
    """Between each pair, then with it."""
    waiting: list[tuple[str, int]] = []
    for token in _TOKEN.finditer(text, max(start - _REACH, 0), end + _REACH):
        first, last = token.span()
        if token["open"]:
            waiting.append((token["open"], first))
            continue
        if token["close"]:
            if not waiting or waiting[-1][0] != _OPENS[token["close"]]:
                continue
            first = waiting.pop()[1]
        yield first + 1, last - 1
        yield first, last
        if token["quoted"] and first < start and end < last:  # brackets in a text pair among themselves
            yield from ((first + 1 + a, first + 1 + b) for a, b in _enclosed(text[first + 1 : last - 1], start - first - 1, end - first - 1))


def _lines(text: str, start: int, end: int) -> Iterator[Span]:
    line_start, line_end = _line_of(text, start, end)
    said = text[line_start:line_end]
    yield line_end - len(said.lstrip()), line_start + len(said.rstrip())
    yield line_start, line_end
    lines = text.split("\n")
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)
    first, last = text.count("\n", 0, start), text.count("\n", 0, end)
    for above, below in _blocks(lines, first, last):
        yield offsets[above], offsets[below + 1] - 1


def _blocks(lines: list[str], first: int, last: int) -> Iterator[Span]:
    """The lines as far right as these, up to an empty one; all of them; those with the line they are under."""
    indents = [len(line) - len(line.lstrip()) if line.strip() else None for line in lines]
    own = min((indent for indent in indents[first : last + 1] if indent is not None), default=None)
    if own is None:
        return
    yield _reached(indents, first, last, lambda indent: indent is not None and indent >= own)
    above, below = _reached(indents, first, last, lambda indent: indent is None or indent >= own)
    yield above, below
    head = next((line for line in range(above - 1, -1, -1) if indents[line] is not None), None)
    if head is not None:
        yield head, below


def _reached(indents: list[int | None], first: int, last: int, goes_on) -> Span:
    """Without the empty lines at its ends."""
    while first > 0 and goes_on(indents[first - 1]):
        first -= 1
    while last + 1 < len(indents) and goes_on(indents[last + 1]):
        last += 1
    while indents[first] is None:
        first += 1
    while indents[last] is None:
        last -= 1
    return first, last


def _line_of(text: str, start: int, end: int) -> Span:
    below = text.find("\n", end)
    return text.rfind("\n", 0, start) + 1, len(text) if below < 0 else below
