from candide.core.debugger import EvalResult
from candide.ui.debug_values import function_start, hover_value, inline_notes, name_at

PY = """import os

def helper(a):
    return a

def main(x, y):
    total = x + y
    label = "x and y"  # y again
    obj.x = total
    return total
"""
LINES = PY.split("\n")


def test_the_name_under_the_pointer_is_the_identifier():
    assert name_at("    total = x + y", 6) == "total"
    assert name_at("    total = x + y", 12) == "x"


def test_a_dotted_name_is_taken_up_to_the_end_of_the_hovered_part():
    line = "    value = point.inner.y + 1"
    assert name_at(line, line.index("point")) == "point"
    assert name_at(line, line.index("inner")) == "point.inner"
    assert name_at(line, line.index("y +")) == "point.inner.y"


def test_there_is_no_name_on_a_blank_a_digit_or_a_keyword():
    assert name_at("    total = x", 2) is None
    assert name_at("x = 12345", 6) is None
    assert name_at("    return x", 6) is None


def test_the_byte_is_a_utf8_offset():
    line = "é = café"
    assert name_at(line, line.encode().index(b"caf")) == "café"


def test_the_function_starts_at_the_nearest_definition_above():
    assert function_start(LINES, "main", 9) == 5
    assert function_start(LINES, "helper", 3) == 2


def test_a_recursive_call_is_not_a_definition():
    lines = ["def f(n):", "    if n:", "        return f(n - 1)", "    return 0"]

    assert function_start(lines, "f", 2) == 0


def test_a_c_declaration_starts_a_function():
    lines = ["int add(int a, int b)", "{", "    int c = a + b;", "    return c;", "}"]

    assert function_start(lines, "add", 3) == 0
    assert function_start(["Foo::bar(int a)", "{", "}"], "Foo::bar(int)", 2) == 0


def test_without_a_definition_it_is_the_twenty_lines_above_and_never_past_the_top():
    lines = [f"line {n}" for n in range(100)]

    assert function_start(lines, "<module>", 50) == 30
    assert function_start(lines, "<module>", 5) == 0


def test_a_definition_farther_than_fifty_lines_up_is_not_looked_for():
    lines = ["def far():"] + ["    pass"] * 70

    assert function_start(lines, "far", 70) == 50


def test_the_notes_list_the_locals_a_line_names_in_line_order():
    notes = inline_notes(LINES, 5, 9, {"x": "1", "y": "2", "total": "3"}, python=True)

    assert notes == [
        (5, "x = 1, y = 2"),
        (6, "total = 3, x = 1, y = 2"),
        (8, "total = 3"),
        (9, "total = 3"),
    ]


def test_a_name_in_a_string_or_a_comment_or_after_a_dot_is_not_the_variable():
    notes = inline_notes(LINES, 7, 8, {"x": "1", "y": "2"}, python=True)

    assert notes == []


def test_a_long_value_is_cut_to_forty_characters():
    [(_block, text)] = inline_notes(["a"], 0, 0, {"a": "v" * 100}, python=True)

    assert text == "a = " + "v" * 39 + "\u2026"


def test_a_note_is_cut_to_a_hundred_and_twenty_characters():
    values = {name: "v" * 100 for name in "abcd"}
    [(_block, text)] = inline_notes(["a b c d"], 0, 0, values, python=True)

    assert len(text) == 120
    assert text.endswith("\u2026")
    assert text.startswith("a = " + "v" * 39 + "\u2026, b = ")


def test_a_value_with_a_newline_shows_on_one_line():
    [(_block, text)] = inline_notes(["a"], 0, 0, {"a": "1\n2"}, python=True)

    assert text == "a = 1 2"


def test_source_that_does_not_tokenize_still_notes_the_lines_before_the_trouble():
    lines = ["a = 1", "b = (", "c = 3"]

    assert inline_notes(lines, 0, 2, {"a": "1"}, python=True) == [(0, "a = 1")]


def test_other_languages_use_an_identifier_scan_without_member_names():
    lines = ["int c = a + b;", "p->a = obj.b + b;"]

    assert inline_notes(lines, 0, 1, {"a": "1", "b": "2"}, python=False) == [
        (0, "a = 1, b = 2"),
        (1, "b = 2"),
    ]


def test_lines_past_the_last_one_and_before_the_first_have_no_notes():
    assert inline_notes(["a", "a", "a"], 1, 1, {"a": "1"}, python=True) == [(1, "a = 1")]


def test_the_hover_shows_name_value_and_type_in_a_code_span():
    assert hover_value("x", EvalResult("1", "int", 0)) == "`x = 1` (int)"
    assert hover_value("x", EvalResult("a`b\nc", "", 0)) == "`x = a'b c`"
