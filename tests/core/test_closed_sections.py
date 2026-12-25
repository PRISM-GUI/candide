import json

from candide.core import closed_sections
from candide.core.closed_sections import ClosedSections, found_again

TEXT = "def f():\n    if x:\n        y\ndef g():\n    if x:\n        z\n"


def test_a_line_is_found_at_its_place_or_at_the_only_one_with_its_text():
    lines = TEXT.split("\n")
    kept = [(0, "def f():"), (1, "    if x:")]
    assert found_again(kept, lines) == [0, 1]
    assert found_again(kept, ["import a", *lines]) == [1]  # which `if`?
    assert found_again(kept, ["other"]) == []


def test_what_is_closed_is_there_the_next_time_and_follows_a_rename(tmp_path):
    closed = ClosedSections(tmp_path)
    closed.note("a.py", TEXT, [0, 3])
    closed.note("b.py", TEXT, [0])
    closed.note("b.py", TEXT, [])
    closed.move("a.py", "c.py")
    closed.write(closed.text())
    again = ClosedSections(tmp_path)
    assert again.paths() == ["c.py"] and again.heads("c.py", TEXT) == [0, 3] and again.heads("a.py", TEXT) == []


def test_a_file_a_cloned_project_shipped_is_checked(tmp_path):
    kept = {"/etc/passwd": [[0, "x"]], "a.py": [[0, "x"], ["0", "x"], [0], 3, [True, "x"]], "b.py": 4}
    (tmp_path / "closed_sections.json").write_text(json.dumps(kept))
    again = ClosedSections(tmp_path)
    assert again.paths() == ["a.py"] and again.heads("a.py", "x") == [0]
    ClosedSections(None).write("{}")


def test_a_line_number_no_file_has_is_not_taken():
    assert found_again([(-1, "b"), (0, "a"), (0, "a")], ["a", "b"]) == [0, 1]
    assert found_again([(0, "a"), (0, "a")], ["a", "b"]) == [0]
    assert closed_sections._checked({"a.py": [[-1, "b"], [0, "a"]]}) == {"a.py": [(0, "a")]}
