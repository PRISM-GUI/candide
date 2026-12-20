from candide.agents.review import FileChanges, Hunk
from candide.ui.review_view import hunk_at, line_changes, list_rows, phantoms


def hunk(old_start, old_count, new_start, new_count, removed=(), added=()):
    return Hunk("a.py", old_start, old_count, new_start, new_count, tuple(removed),
                tuple(added), b"", b"")


def file(*hunks, kind="modified", conflicts=(), path="a.py"):
    return FileChanges(path, kind, tuple(hunks), frozenset(conflicts))


def test_modified_hunk_gives_header_and_removed_rows():
    changes = file(hunk(3, 2, 3, 1, removed=["x", "y"], added=["z"]))

    assert phantoms(changes, 10) == [
        (2, "header", ["Keep", "Drop"], 0),
        (2, "removed", ["x", "y"], 0),
    ]


def test_pure_insertion_gives_header_only():
    changes = file(hunk(4, 0, 5, 2, added=["a", "b"]))

    assert phantoms(changes, 10) == [(4, "header", ["Keep", "Drop"], 0)]


def test_deletion_at_end_anchors_after_last_block():
    changes = file(hunk(9, 1, 8, 0, removed=["gone"]))

    assert phantoms(changes, 8) == [
        (8, "header", ["Keep", "Drop"], 0),
        (8, "removed", ["gone"], 0),
    ]


def test_deletion_anchor_is_capped_at_block_count():
    changes = file(hunk(9, 1, 20, 0, removed=["gone"]))

    assert phantoms(changes, 8)[0][0] == 8


def test_conflict_header_words():
    changes = file(hunk(1, 1, 1, 1, removed=["a"], added=["b"]), conflicts={0})

    assert phantoms(changes, 3)[0] == (0, "header", ["conflict", "Drop"], 0)


def test_hunk_at_finds_the_change_under_the_caret():
    changes = file(hunk(2, 1, 2, 2, added=["a", "b"]), hunk(9, 1, 10, 1))

    assert [hunk_at(changes, b) for b in (0, 1, 2, 3, 4, 8, 9, 10)] == [
        0, 0, 0, 1, 1, 1, 1, None]


def test_hunk_at_finds_a_deletion_at_its_anchor():
    changes = file(hunk(5, 1, 4, 0, removed=["x"]))

    assert (hunk_at(changes, 4), hunk_at(changes, 5)) == (0, None)


def test_line_changes_mark_added_and_modified():
    changes = file(
        hunk(1, 0, 2, 3, added=["a", "b", "c"]),
        hunk(8, 1, 9, 2, removed=["x"], added=["y", "z"]),
        hunk(20, 1, 21, 0, removed=["q"]),
    )

    assert line_changes(changes) == [(1, 3, "added"), (8, 2, "modified")]


def test_list_rows_count_pending_hunks_and_keep_special_files():
    files = [
        file(hunk(1, 1, 1, 1), hunk(5, 1, 5, 1), path="m.py"),
        file(kind="binary", path="b.png"),
        file(kind="binary", conflicts={0}, path="c.png"),
        file(kind="unsupported", path="u.lnk"),
    ]

    assert list_rows(files) == [("m.py", 2), ("b.png", 1), ("c.png", 0), ("u.lnk", 0)]
