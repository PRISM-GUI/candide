import json

from candide.core.bookmarks import Bookmarks
from candide.core.core import open_workspace


def _marked(**files):
    bookmarks = Bookmarks()
    for name, lines in files.items():
        bookmarks.set_lines(name, lines)
    return bookmarks


def test_from_one_to_the_next_through_the_files_and_round():
    bookmarks = _marked(a=[2, 7], b=[0])
    assert [bookmarks.after("a", line) for line in (0, 2, 7)] == [("a", 2), ("a", 7), ("b", 0)]
    assert bookmarks.after("b", 0) == ("a", 2) and bookmarks.after("a", 2, -1) == ("b", 0) and bookmarks.after("b", 0, -1) == ("a", 7)
    assert Bookmarks().after("a", 0) is None


def test_a_bookmark_is_found_again_in_a_file_changed_elsewhere():
    bookmarks = _marked(a=[1, 3])
    bookmarks.note("a", ["one", "two", "", "  four", "two"])
    bookmarks.settle("a", ["zero", "zero", "one", "two", "", "four", "two"])
    assert bookmarks.lines("a") == [3, 5]
    bookmarks.settle("a", ["all", "new"])
    assert bookmarks.lines("a") == [1]


def test_they_are_kept_for_the_next_time(tmp_path):
    (tmp_path / "a.py").write_text("one\ntwo\n")
    core = open_workspace(tmp_path)
    core.bookmarks.toggle("a.py", 1)
    core.bookmarks.note("a.py", ["one", "two"])
    core.close()
    core = open_workspace(tmp_path)
    assert [(path, line, each.text) for path, line, each in core.bookmarks.all()] == [("a.py", 1, "two")]
    core.close()
    file = tmp_path / ".candide" / "bookmarks.json"
    file.write_text(json.dumps({"a.py": [{"line": -1, "text": ""}, {"line": 0}, {"line": "1", "text": ""}, {"line": 0, "text": "x" * 9000}, 3], "../b": []}))
    core = open_workspace(tmp_path)
    assert [(line, len(each.text)) for line, each in core.bookmarks.items("a.py")] == [(0, 200)]
    core.close()
