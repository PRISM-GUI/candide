"""What clang-tidy's removals leave alone goes with them, as its own --fix does."""

import pytest

from candide.core.tidy_cleanup import Removed, without_orphans


def _without(text: str, *removed: str) -> str:
    places = []
    for each in removed:
        at = text.index(each)
        text = text[:at] + text[at + len(each) :]
        places = [place._replace(at=place.at - len(each)) if place.at > at else place for place in places]
        places.append(Removed(at, each[-1] in ")}"))
    return without_orphans(text, places)


@pytest.mark.parametrize(
    ("text", "removed", "left"),
    [
        ('static_assert(a<b>, "");', ['""'], "static_assert(a<b>);"),
        ("f(one, two)", ["one"], "f(two)"),
        ("f(one, two, three)", ["two"], "f(one, three)"),
        ("f(one, two, three)", ["two", "three"], "f(one)"),
        ("f(one, two)", ["one", "two"], "f()"),
        ("f(one)", ["one"], "f()"),
        ("A() : a(1) {}", ["a(1)"], "A() {}"),
        ("A() : a(1), b(2) {}", ["a(1)"], "A() : b(2) {}"),
        ("A() : a(1), b{2} {}", ["b{2}"], "A() : a(1) {}"),
        ("A() : a(1), b(2) {}", ["a(1)", "b(2)"], "A() {}"),
        ("A()\n  : a(1)\n  , b(2)\n{", ["b(2)"], "A()\n  : a(1)\n  \n{"),
        ("f(a, T{1})", ["T"], "f(a, {1})"),
        ("x = b::c, d;", ["c"], "x = b::, d;"),
        ("\u00e9(\u00e9, two)", ["two"], "\u00e9(\u00e9)"),
        ("virtual ~A()", ["virtual "], "~A()"),
        ("one", ["one"], ""),
    ],
)
def test_a_comma_or_a_colon_left_alone_goes_too(text, removed, left):
    assert _without(text, *removed) == left


def test_a_comma_beside_a_new_text_stays():
    assert without_orphans("f(one, three)", [Removed(7, False)]) == "f(one, three)"


def test_thousands_of_them_are_quick():
    text = "f(a, );\n" * 20_000
    assert without_orphans(text, [Removed(8 * line + 5, False) for line in range(20_000)]) == "f(a);\n" * 20_000
