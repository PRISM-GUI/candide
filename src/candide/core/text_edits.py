"""What the Edit menu does to a text by itself: lines sorted or joined, letters made upper or lower case. Places are (line, byte), as
the editor counts."""

from __future__ import annotations

from collections.abc import Callable, Iterable

Place = tuple[int, int]
Span = tuple[Place, Place]
Edit = tuple[Place, Place, str]


def sorted_lines(lines: list[str]) -> list[str]:
    """As a person sorts: capitals beside the small letters."""
    return sorted(lines, key=lambda line: (line.casefold(), line))


def joined_lines(lines: list[str]) -> list[str]:
    """The first keeps its margin; one space between two."""
    first, *rest = lines
    return [" ".join([first.rstrip(), *filter(None, (line.strip() for line in rest))]) if any(map(str.strip, rest)) else first]


_LINES: dict[str, Callable[[list[str]], list[str]]] = {"Sort Lines": sorted_lines, "Join Lines": joined_lines}
_LETTERS: dict[str, Callable[[str], str]] = {"Upper Case": str.upper, "Lower Case": str.lower}
ACTS = (*_LINES, *_LETTERS)


def edits_of(act: str, text: str, selections: Iterable[Span]) -> list[Edit]:
    """What to replace, the last first. Without a selection: the word at the caret for the letters, this line and the next to join; none
    to sort."""
    lines = text.split("\n")
    spans = sorted({(min(span), max(span)) for span in selections})
    found = [_of_letters(_LETTERS[act], lines, *span) if act in _LETTERS else _of_lines(act, lines, *span) for span in spans]
    kept: list[Edit] = []
    for edit in filter(None, found):  # two selections in one line sort it once
        if not kept or edit[0] >= kept[-1][1]:
            kept.append(edit)
    return kept[::-1]


def _of_lines(act: str, lines: list[str], start: Place, end: Place) -> Edit | None:
    first, last = start[0], end[0] - (end[1] == 0 and end[0] > start[0])
    if start == end or first == last:
        if act != "Join Lines" or first + 1 >= len(lines):
            return None
        last = first + 1
    old = lines[first : last + 1]
    new = _LINES[act](old)
    return None if new == old else ((first, 0), (last, len(lines[last].encode())), "\n".join(new))


def _of_letters(change: Callable[[str], str], lines: list[str], start: Place, end: Place) -> Edit | None:
    if start == end:
        start, end = _word(lines, start)
    old = between(lines, start, end)
    new = change(old)
    return None if new == old else (start, end, new)


def _word(lines: list[str], at: Place) -> Span:
    line = lines[at[0]]
    first = last = len(line.encode()[: at[1]].decode(errors="ignore"))
    while first > 0 and _in_word(line[first - 1]):
        first -= 1
    while last < len(line) and _in_word(line[last]):
        last += 1
    return (at[0], len(line[:first].encode())), (at[0], len(line[:last].encode()))


def _in_word(letter: str) -> bool:
    return letter.isalnum() or letter == "_"


def between(lines: list[str], start: Place, end: Place) -> str:
    if start[0] == end[0]:
        return lines[start[0]].encode()[start[1] : end[1]].decode()
    first, last = lines[start[0]].encode()[start[1] :].decode(), lines[end[0]].encode()[: end[1]].decode()
    return "\n".join([first, *lines[start[0] + 1 : end[0]], last])


def end_of(start: Place, text: str) -> Place:
    """Where `text` ends that begins at `start`."""
    *before, last = text.split("\n")
    return start[0] + len(before), len(last.encode()) + (0 if before else start[1])
