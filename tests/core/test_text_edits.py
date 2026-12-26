import pytest

from candide.core.text_edits import edits_of, end_of

TEXT = "  b é\nA x\n\na = Straße_1 + c\nlast"


def _done(act, text, *selections):
    for start, end, new in edits_of(act, text, selections):
        lines = text.split("\n")
        before = "\n".join([*lines[: start[0]], lines[start[0]].encode()[: start[1]].decode()])
        after = "\n".join([lines[end[0]].encode()[end[1] :].decode(), *lines[end[0] + 1 :]])
        text = before + new + after
    return text


@pytest.mark.parametrize(
    "act, selections, wanted",
    [
        ("Sort Lines", [((0, 2), (3, 1))], "\n  b é\na = Straße_1 + c\nA x\nlast"),
        ("Sort Lines", [((3, 0), (0, 0))], "\n  b é\nA x\na = Straße_1 + c\nlast"),  # line 4 is not selected
        ("Sort Lines", [((1, 1), (1, 1))], TEXT),
        ("Join Lines", [((0, 1), (3, 1))], "  b é A x a = Straße_1 + c\nlast"),
        ("Join Lines", [((1, 1), (1, 1))], "  b é\nA x\na = Straße_1 + c\nlast"),
        ("Join Lines", [((4, 1), (4, 1))], TEXT),
        ("Upper Case", [((3, 6), (3, 6))], "  b é\nA x\n\na = STRASSE_1 + c\nlast"),
        ("Upper Case", [((0, 0), (1, 0)), ((3, 0), (3, 1))], "  B É\nA x\n\nA = Straße_1 + c\nlast"),
        ("Lower Case", [((0, 4), (1, 2))], "  b é\na x\n\na = Straße_1 + c\nlast"),
        ("Lower Case", [((2, 0), (2, 0))], TEXT),
    ],
)
def test_what_an_act_makes_of_the_text(act, selections, wanted):
    assert _done(act, TEXT, *selections) == wanted


def test_two_selections_in_the_same_lines_sort_them_once():
    assert _done("Sort Lines", "c\nb\na", ((0, 0), (1, 1)), ((1, 0), (2, 1))) == "b\nc\na"


def test_where_a_text_ends():
    assert end_of((2, 3), "éa") == (2, 6) and end_of((2, 3), "x\né") == (3, 2)
