import pytest

from candide.core.conflicts import BOTH, FIRST, SECOND, find, markers_left, take

PLAIN = "a\n<<<<<<< HEAD\nours\n=======\ntheirs\nmore\n>>>>>>> origin/main\nz\n"
DIFF3 = "<<<<<<< HEAD\nours\n||||||| 1234567\nbefore\n=======\ntheirs\n>>>>>>> fix (a: b)\n"


def _apply(text, which, index=0):
    """As an editor replaces it: by (line, byte) ends."""
    (first, start), (last, end), new = take(text, find(text)[index], which)
    lines = text.encode().split(b"\n")
    offset = lambda line, byte: sum(len(each) + 1 for each in lines[:line]) + byte
    data = text.encode()
    return (data[: offset(first, start)] + new.encode() + data[offset(last, end) :]).decode()


def test_a_conflict_and_its_sides():
    (conflict,) = find(PLAIN)
    assert (conflict.begin, conflict.base, conflict.middle, conflict.end) == (1, None, 3, 6)
    assert (conflict.first_label, conflict.second_label) == ("HEAD", "origin/main")
    assert _apply(PLAIN, FIRST) == "a\nours\nz\n"
    assert _apply(PLAIN, SECOND) == "a\ntheirs\nmore\nz\n"
    assert _apply(PLAIN, BOTH) == "a\nours\ntheirs\nmore\nz\n"


def test_what_it_was_before_is_no_side():
    (conflict,) = find(DIFF3)
    assert conflict.base == 2 and conflict.sure
    assert _apply(DIFF3, BOTH) == "ours\ntheirs\n"


def test_lines_that_end_like_on_windows():
    text = PLAIN.replace("\n", "\r\n")
    assert find(text) == find(PLAIN)
    assert _apply(text, SECOND) == "a\r\ntheirs\r\nmore\r\nz\r\n"


def test_a_side_that_removed_everything_and_no_newline_at_the_end():
    text = "a\n<<<<<<< HEAD\n=======\nb\n>>>>>>> x"
    assert _apply(text, FIRST) == "a\n"
    assert _apply(text, SECOND) == "a\nb"


def test_a_conflict_inside_the_text_before_is_part_of_it():
    inner = "<<<<<<<<< Temporary merge branch 1\nx\n=========\ny\n>>>>>>>>> Temporary merge branch 2\n"
    assert _apply(DIFF3.replace("before\n", inner), FIRST) == "ours\n"
    same_length = "<<<<<<< one\nx\n=======\ny\n>>>>>>> two\n"
    (conflict,) = find(DIFF3.replace("before\n", same_length))
    assert conflict.sure and conflict.second_label == "fix (a: b)"
    assert _apply(DIFF3.replace("before\n", same_length), SECOND) == "theirs\n"


def test_two_conflicts():
    text = PLAIN + PLAIN
    assert [each.begin for each in find(text)] == [1, 9]
    assert _apply(text, FIRST, 1) == PLAIN + "a\nours\nz\n"


def test_a_title_underlined_inside_is_not_decided():
    (conflict,) = find("<<<<<<< HEAD\nTitle\n=======\n=======\nOther\n>>>>>>> x\n")
    assert not conflict.sure


@pytest.mark.parametrize(
    "text", ["", "Title\n=======\n", "<<<<<<< HEAD\nx\n", "<<<<<<<HEAD\nx\n=======\n>>>>>>>x\n", ">>>>>>> x\n", " <<<<<<< a\n=======\n>>>>>>> b\n"]
)
def test_what_is_no_whole_conflict(text):
    assert find(text) == []


def test_markers_left():
    assert markers_left("a\n>>>>>>> x\n") and markers_left("<<<<<<< HEAD\n") and markers_left("|||||||\n")
    assert not markers_left("Title\n=======\n<<<<<<<< a\n")
