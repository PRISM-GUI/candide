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


def test_the_warnings_of_libraries_kept_in_the_project_are_under_one_row_at_the_end():
    tree = ProblemsTree()
    tree.set_all([
        _fact("subprojects/fmt/a.h", 1, "w", "warning"), _fact("subprojects/fmt/a.h", 2, "w", "warning"), _fact("subprojects/z/b.h", 1, "w", "warning"),
        _fact("subprojects/fmt/c.h", 1, "does not compile"), _fact("src/a.c", 1, "mine", "warning"),
    ])
    assert _rows(tree) == ["c.h (1)", "  2:5  does not compile", "a.c (1)", "  2:5  mine", "Libraries kept in the project (3)", "  a.h (2)", "  b.h (1)"]
    group = tree.root_at(2)
    file = tree.child_at(group, 0)
    assert tree.parent(file) == group and tree.parent(tree.child_at(file, 1)) == file and tree.parent(group) is None
    assert tree.label(tree.child_at(file, 1)) == "3:5  w" and tree.tone(group) == "warning" and tree.note(group) == ""
    assert count_text(tree.all()) == "1 error, 1 warning" and group not in tree.files(), "neither counted nor unfolded"
    assert len(tree.text_of(group).splitlines()) == 3
    tree.set_current("subprojects/fmt/a.h")
    assert _rows(tree)[0] == "a.h (2)" and tree.parent(file) is None
    tree.activate(group)


def test_what_a_compiler_notes_elsewhere_is_below_the_problem():
    tree, opened, places = ProblemsTree(), [], []
    tree.open, tree.open_place = opened.append, lambda *place: places.append(place)
    fact = _fact("src/a.cpp", 4, "no matching function for call to 'f(int)'")
    fact.data["notes"] = ["src/a.h:3:6: candidate: 'void f(char*)'", "/usr/include/v.h:12:1: another", "on by default"]
    tree.set_all([fact])
    problem = tree.child_at(tree.root_at(0), 0)
    notes = [tree.child_at(problem, index) for index in range(tree.child_count(problem))]
    assert [tree.label(note) for note in notes] == ["a.h:3 candidate: 'void f(char*)'", "v.h:12 another", "on by default"]
    assert {tree.parent(note) for note in notes} == {problem} and tree.parent(problem) == tree.root_at(0)
    assert (tree.child_count(notes[0]), tree.tone(notes[0]), tree.tone(problem)) == (0, "info", "error")
    for note in notes:
        tree.activate(note)
    assert places == [("src/a.h", 2), ("/usr/include/v.h", 11)] and opened == [fact]
    tree.set_all([])
    assert tree.label(notes[0]) == ""


def test_a_note_that_its_error_names_is_no_row_of_its_own():
    """The build names the note in the error's data; a server says it again as a problem of its own, with its
    own column."""
    tree = ProblemsTree()
    error = _fact("src/a.cpp", 4, "no matching function for call to 'f(int)'")
    error.data["notes"] = ["src/a.h:3:6: candidate: 'void f(char*)'"]
    note = _fact("src/a.h", 2, "candidate: 'void f(char*)'", "info")
    tree.set_all([error, note])
    assert _rows(tree) == ["a.cpp (1)", "  5:5  no matching function for call to 'f(int)'"]
    problem = tree.child_at(tree.root_at(0), 0)
    assert tree.label(tree.child_at(problem, 0)) == "a.h:3 candidate: 'void f(char*)'"
    tree.set_file("src/a.cpp", [])  # the error is gone: nothing else says the note
    assert _rows(tree) == ["a.h (1)", "  3:5  candidate: 'void f(char*)'"]
    tree.set_file("src/a.cpp", [error])
    assert _rows(tree) == ["a.cpp (1)", "  5:5  no matching function for call to 'f(int)'"]


def test_a_hint_that_no_error_names_keeps_its_row():
    tree = ProblemsTree()
    error = _fact("src/a.cpp", 4, "no matching function for call to 'f(int)'")
    error.data["notes"] = ["on by default"]
    tree.set_all([error, _fact("src/a.h", 2, "another candidate", "info")])
    assert _rows(tree) == [
        "a.cpp (1)",
        "  5:5  no matching function for call to 'f(int)'",
        "a.h (1)",
        "  3:5  another candidate",
    ]
