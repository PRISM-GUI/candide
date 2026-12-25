import pytest

from candide.core.calls import OpenCall, name_at, open_call


def _call(marked):
    """`|` is the caret."""
    before = marked.split("|")[0]
    lines = marked.replace("|", "").split("\n")
    return open_call(lines, before.count("\n"), len(before.rpartition("\n")[2]))


@pytest.mark.parametrize(
    "marked, expected",
    [
        ("area(|)", OpenCall(0, 4, "area")),
        ("x = area(1, 2|)", OpenCall(0, 8, "area")),
        ("outer(inner(1), |)", OpenCall(0, 5, "outer")),
        ("outer(inner(1|))", OpenCall(0, 11, "inner")),
        ("f([1, 2|])", OpenCall(0, 1, "f")),
        ("f(\n    a,\n    b|", OpenCall(0, 1, "f")),
        ('f("a) b", |', OpenCall(0, 1, "f")),
        ('f("a, b|', OpenCall(0, 1, "f")),
        ("make<int>(|", OpenCall(0, 9, "make")),
        ("f()(|", OpenCall(0, 3, "")),
        ("area(1)|", None),
        ("(1 + |2)", None),
        ("if (a|", None),
        ("f(1;\ng = |", None),
        ("|", None),
    ],
)
def test_the_call_the_caret_is_in(marked, expected):
    assert _call(marked) == expected


def test_no_line_has_no_call():
    assert open_call([], 0, 0) is None


@pytest.mark.parametrize("column, name", [(0, "été"), (3, "été"), (5, ""), (6, "b2"), (8, "b2")])
def test_the_name_at_the_caret(column, name):
    assert name_at("été + b2", column) == name
