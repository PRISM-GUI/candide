import random

import pytest

from candide.neovim.mirror import Edit, LineChange, Mirror, edit_of, in_document, line_difference, lines_of


def made(text, edit):
    """`edit` made to `text`, as a document would."""
    data = text.encode()
    lines = data.split(b"\n")

    def offset(place):
        return sum(len(line) + 1 for line in lines[: place[0]]) + place[1]

    return (data[: offset(edit.start)] + edit.text.encode() + data[offset(edit.end) :]).decode()


def test_the_last_line_break_starts_no_line():
    assert lines_of("a\nb\n") == ["a", "b"] == lines_of("a\nb")
    assert lines_of("") == [""] == lines_of("\n")
    assert lines_of("a\n\n") == ["a", ""]


@pytest.mark.parametrize("text, change, after", [
    ("a\nb\nc\n", LineChange(1, 2, ["é"]), "a\né\nc\n"),
    ("a\nb\nc\n", LineChange(1, 1, ["x", "y"]), "a\nx\ny\nb\nc\n"),
    ("a\nb\n", LineChange(2, 2, ["x"]), "a\nb\nx\n"),
    ("a\nb", LineChange(2, 2, ["x"]), "a\nb\nx"),
    ("a\nb\nc\n", LineChange(0, 1, []), "b\nc\n"),
    ("a\nb\nc\n", LineChange(1, 3, []), "a\n"),
    ("a\nb\n", LineChange(0, 2, []), "\n"),
    ("a\nb\n", LineChange(0, 2, [""]), "\n"),
    ("", LineChange(0, 1, ["x"]), "x"),
    ("a\n", LineChange(0, 1, ["a"]), "a\n"),
])
def test_neovims_change_made_to_the_document(text, change, after):
    edit = edit_of(change, lines_of(text))
    assert (text if edit is None else made(text, edit)) == after


def test_only_what_changed_is_replaced():
    assert edit_of(LineChange(1, 2, ["héxo"]), ["", "héo"]) == Edit((1, 3), (1, 3), "x")


def test_a_wrong_number_of_lines_is_noticed():
    mirror = Mirror(["a", "b"])
    assert mirror.told(LineChange(0, 1, ["x", "y"]), 3) and mirror.lines == ["x", "y", "b"] and mirror.seen == 1
    assert mirror.told(LineChange(0, 3, []), 1) and mirror.lines == [""]
    assert not mirror.told(LineChange(0, 1, ["x"]), 7)


@pytest.mark.parametrize("text, expected", [
    ("a\nb\nc\nd\n", LineChange(1, 2, ["N"])),
    ("0\n1\na\nb\nc\nd\n", LineChange(3, 4, ["N"])),  # changed above
    ("a\nb\nc\nX\n", LineChange(1, 2, ["N"])),  # below
    ("a\nX\nc\nd\n", None),  # the same line: the document wins
])
def test_a_change_made_while_the_document_changed_too(text, expected):
    assert in_document(LineChange(1, 2, ["N"]), ["a", "b", "c", "d"], text) == expected


def test_the_two_sides_always_meet():
    """Both change at once; the document takes what it can of Neovim's, then sends what still differs."""
    chance = random.Random(7)

    def some_change(lines):
        first = chance.randint(0, len(lines))
        last = chance.randint(first, len(lines))
        return LineChange(first, last, [chance.choice(["", "a", "bé", "ccc"]) for _ in range(chance.randint(0, 3))])

    for _ in range(3000):
        before = [chance.choice(["", "a", "bé", "ccc"]) for _ in range(chance.randint(1, 6))]
        text = "\n".join(before) + "\n"
        if chance.random() < 0.5 and (own := edit_of(some_change(before), before)):
            text = made(text, own)
        mirror = Mirror(list(before))
        change = some_change(before)
        mirror.told(change, 0)
        moved = in_document(change, before, text)
        if moved is not None and (edit := edit_of(moved, lines_of(text))):
            text = made(text, edit)
        if left := mirror.difference(text):
            mirror.told(left, 0)
        assert mirror.lines == lines_of(text), (before, change, text)


def test_the_difference_is_small():
    assert line_difference(["a", "b", "c"], ["a", "x", "c"]) == LineChange(1, 2, ["x"])
    assert line_difference(["a", "a"], ["a", "a", "a"]) == LineChange(2, 2, ["a"])
    assert line_difference(["a"], ["a"]) is None
