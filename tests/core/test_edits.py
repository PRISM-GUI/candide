import time

import pytest

from candide.core.code_model import TextEdit
from candide.core.edits import _unit_to_index, apply_edits, indentation_found, still_fit
from candide.core.location import Position, Range


def _edit(start, end, new_text):
    return TextEdit("a.py", Range(Position(*start), Position(*end)), new_text)


def test_one_edit():
    assert apply_edits("abc", [_edit((0, 1), (0, 2), "X")]) == "aXc"


def test_several_edits_on_one_line():
    edits = [
        _edit((0, 0), (0, 1), "1"),
        _edit((0, 2), (0, 3), "3"),
    ]
    assert apply_edits("abc", edits) == "1b3"


def test_an_edit_spanning_two_lines():
    edits = [_edit((0, 1), (1, 1), "X\nY")]
    assert apply_edits("ab\ncd", edits) == "aX\nYd"


def test_an_insertion_at_an_empty_range():
    edits = [_edit((0, 1), (0, 1), "XY")]
    assert apply_edits("abc", edits) == "aXYbc"


def test_non_ascii_before_the_edit_on_its_line():
    # units: é is 0, 😀 is 1-2, x is 3, " " is 4
    text = "é😀x = 1"
    edits = [_edit((0, 3), (0, 4), "y")]
    assert apply_edits(text, edits) == "é😀y = 1"


def test_the_helper_counts_units_not_bytes_or_code_points():
    line = "é😀abc"
    assert _unit_to_index(line, 0) == 0
    assert _unit_to_index(line, 1) == 1  # é: one unit, two bytes
    assert _unit_to_index(line, 2) == 1  # a unit inside the emoji's pair
    assert _unit_to_index(line, 3) == 2  # after the emoji
    assert _unit_to_index(line, 6) == 5  # past the end of the line


def test_overlapping_edits_raise():
    edits = [
        _edit((0, 0), (0, 2), "X"),
        _edit((0, 1), (0, 3), "Y"),
    ]
    with pytest.raises(ValueError):
        apply_edits("abc", edits)


def test_a_trailing_newline_is_kept():
    assert apply_edits("abc\n", [_edit((0, 0), (0, 1), "1")]) == "1bc\n"


def test_edits_given_out_of_order():
    edits = [
        _edit((0, 2), (0, 3), "3"),
        _edit((0, 0), (0, 1), "1"),
    ]
    assert apply_edits("abc", edits) == "1b3"


def test_an_edit_may_end_on_the_line_after_the_last_one():
    # LSP allows it: "up to the end of the file", as a formatter's whole-file edit sends.
    whole = TextEdit("a.py", Range(Position(0, 0), Position(2, 0)), "x\n")
    assert apply_edits("a\nb", [whole]) == "x\n"


def test_changed_span_is_the_one_range_between_the_common_start_and_end():
    from candide.core.edits import changed_span

    assert changed_span("def f( x ):\n    return  x\n", "def f(x):\n    return x\n") == (
        (0, 6),
        (1, 11),
        "x):\n    return",
    )


def test_changed_span_counts_bytes_within_a_line():
    from candide.core.edits import changed_span

    assert changed_span("é = 1\n", "é = 2\n") == ((0, 5), (0, 6), "2")


def test_no_change_no_span():
    from candide.core.edits import changed_span

    assert changed_span("same", "same") is None
    assert changed_span("aa", "aaa") == ((0, 2), (0, 2), "a")  # the common end does not overlap the start


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", None),
        ("a\nb\n", None),
        ("if a:\n  b\n  if c:\n    d\n", (2, True)),
        ("if a:\n    b\nf(a,\n  b)\nif c:\n    d\n", (4, True)),
        ("f() {\n\tb;\n\n\tc;\n}\n", (4, False)),
        ("/*\n * a\n * b\n */\nvoid f() {\n  g();\n}\n", (2, True)),
    ],
)
def test_a_text_tells_how_it_is_indented(text, expected):
    assert indentation_found(text) == expected


def test_the_beginning_of_a_long_text_says_how_it_is_indented():
    started = time.process_time()
    assert indentation_found("if a:\n  b\n" * 300_000) == (2, True)
    assert time.process_time() - started < 0.1


def test_edits_that_come_late_fit_when_the_text_above_is_as_it_was():
    old, typed = "import os\n\nx = my", "import os\n\nx = myHelper(1)\ny = 2"
    above, extends = _edit((1, 0), (1, 0), "import b\n"), _edit((0, 9), (0, 9), ", b")
    assert still_fit([above, extends], old, typed, 2)
    assert not still_fit([above], old, "import sys\n\nx = myHelper", 2)
    assert still_fit([_edit((0, 0), (0, 0), "import b\n")], old, "# new\n" + typed, 2)
    assert not still_fit([_edit((2, 0), (2, 1), "y")], old, typed, 2)
    assert still_fit([], old, typed, 2)
