"""An edit told by its range gives the same text at the other end."""

import random
import time

import pytest
from lsprotocol import types

from candide.lsp.text_change import text_change


def _applied(old, change):
    if isinstance(change, types.TextDocumentContentChangeWholeDocument):
        return change.text
    begin, end = (_index(old, place) for place in (change.range.start, change.range.end))
    return old[:begin] + change.text + old[end:]


def _index(text, place):
    lines = text.split("\n")
    before = lines[place.line].encode("utf-16-le")[: 2 * place.character].decode("utf-16-le")
    return sum(len(line) + 1 for line in lines[: place.line]) + len(before)


@pytest.mark.parametrize("old, new, place, text", [
    ("a\nbc\n", "a\nbxc\n", (1, 1, 1, 1), "x"),
    ("a\nbc\n", "a\nb\n", (1, 1, 1, 2), ""),
    ("", "a\n", (0, 0, 0, 0), "a\n"),
    ("a\n", "", (0, 0, 1, 0), ""),
    ("aa", "aaa", (0, 2, 0, 2), "a"),
    ("é😀b", "é😀cb", (0, 3, 0, 3), "c"),  # counted in UTF-16
    ("a", "a", (0, 1, 0, 1), ""),
])  # fmt: skip
def test_an_edit_is_the_part_that_changed(old, new, place, text):
    change = text_change(old, new)
    start, end = change.range.start, change.range.end
    assert ((start.line, start.character, end.line, end.character), change.text) == (place, text)


def test_whatever_the_edit_the_other_end_has_the_same_text():
    given = random.Random(1)
    write = lambda: "".join(given.choices("ab\né😀", k=given.randrange(12)))
    for _time in range(3000):
        old = write() + write()
        at, to = sorted(given.choices(range(len(old) + 1), k=2))
        new = old[:at] + write() + old[to:]
        assert _applied(old, text_change(old, new)) == new


def test_with_a_carriage_return_the_whole_text_goes():
    assert text_change("a\rb", "a\rbc") == types.TextDocumentContentChangeWholeDocument(text="a\rbc")


def test_a_key_in_a_long_file_is_quick():
    old = "some words of a line\n" * 50_000
    began = time.perf_counter()
    change = text_change(old, old[:500_000] + "x" + old[500_000:])
    assert change.text == "x" and time.perf_counter() - began < 0.5
