from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.ui.problems import ProblemsTree, count_text


def _fact(path, line, message, severity="error"):
    at = Position(line, 4)
    return Fact("diagnostic", Location(path, Range(at, at)), "test", None, message, data={"severity": severity})


def _rows(tree):
    rows = []
    for root in (tree.root_at(i) for i in range(tree.root_count())):
        rows.append(tree.label(root))
        rows += ["  " + tree.label(tree.child_at(root, i)) for i in range(tree.child_count(root))]
    return rows


def test_what_the_build_and_the_language_server_both_say_shows_once():
    tree = ProblemsTree()
    tree.set_all([_fact("a.rs", 1, "unused `x` [unused_variables]"), _fact("a.rs", 1, "unused `x`\non by default"), _fact("a.rs", 2, "unused `x`")])
    assert _rows(tree) == ["a.rs (2)", "  2:5  unused `x` [unused_variables]", "  3:5  unused `x`"]


def test_every_file_the_open_one_first_then_errors_before_warnings():
    tree = ProblemsTree()
    tree.set_all([_fact("b.py", 9, "two\nlines"), _fact("b.py", 1, "one"), _fact("src/a.py", 0, "hm", "warning"), _fact("z.py", 0, "z", "warning")])
    tree.set_current("z.py")
    assert _rows(tree) == ["z.py (1)", "  1:5  z", "b.py (2)", "  2:5  one", "  10:5  two lines", "a.py (1)", "  1:5  hm"]
    warned = tree.root_at(2)
    assert (tree.note(warned), tree.tone(warned)) == ("src", "warning")
    assert (tree.note(tree.root_at(1)), tree.tone(tree.root_at(1))) == ("", "error")
    assert count_text(tree.all()) == "2 errors, 2 warnings"
    assert tree.text().splitlines()[1] == "b.py:2:5: error: one"


def test_a_row_keeps_its_id_and_opens_its_place():
    tree, opened = ProblemsTree(), []
    tree.open = opened.append
    fact = _fact("b.py", 1, "one")
    tree.set_all([fact])
    row = tree.root_at(0)
    tree.set_file("a.py", [_fact("a.py", 1, "x")])
    assert tree.root_at(1) == row
    tree.activate(row)
    tree.activate(tree.child_at(row, 0))
    assert opened == [fact]
    tree.set_file("b.py", [])
    assert _rows(tree) == ["a.py (1)", "  2:5  x"]
    assert tree.label(tree.child_at(row, 0)) == "" and not tree.has_children(row)
    assert count_text([]) == ""


def test_a_file_with_very_many_problems_shows_its_errors_and_says_how_many_it_has():
    tree = ProblemsTree()
    tree.set_all([_fact("a.py", line, "w", "warning") for line in range(2500)] + [_fact("a.py", 9000, "the error")])
    assert tree.label(tree.root_at(0)) == "a.py (2000 of 2501)"
    assert tree.label(tree.child_at(tree.root_at(0), 1999)).endswith("the error")
    tree.set_file("a.py", [_fact("a.py", line, "w", "warning") for line in range(300)])
    assert tree.label(tree.root_at(0)) == "a.py (300)"
