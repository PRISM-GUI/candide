from plugins.test_notebook_review import _changed as notebook_changed, _text as nb_text

from candide.agents.review import FileChanges, Hunk
from candide.ui.review_view import change_block, hunk_at, line_changes, phantoms, Shown, shown


def hunk(old_start, old_count, new_start, new_count, removed=(), added=()):
    return Hunk("a.py", old_start, old_count, new_start, new_count, tuple(removed),
                tuple(added), b"", b"")


def file(*hunks, kind="modified", conflicts=(), path="a.py"):
    return FileChanges(path, kind, tuple(hunks), frozenset(conflicts))


def _phantoms(changes, block_count):
    return phantoms(Shown("\n" * (block_count - 1), changes))


def test_modified_hunk_gives_header_and_removed_rows():
    changes = file(hunk(3, 2, 3, 1, removed=["x", "y"], added=["z"]))

    assert _phantoms(changes, 10) == [
        (2, "header", ["Keep", "Drop"], 0),
        (2, "removed", ["x", "y"], 0),
    ]


def test_pure_insertion_gives_header_only():
    changes = file(hunk(4, 0, 5, 2, added=["a", "b"]))

    assert _phantoms(changes, 10) == [(4, "header", ["Keep", "Drop"], 0)]


def test_deletion_at_end_anchors_after_last_block():
    changes = file(hunk(9, 1, 8, 0, removed=["gone"]))

    assert _phantoms(changes, 8) == [
        (8, "header", ["Keep", "Drop"], 0),
        (8, "removed", ["gone"], 0),
    ]


def test_deletion_anchor_is_capped_at_block_count():
    changes = file(hunk(9, 1, 20, 0, removed=["gone"]))

    assert _phantoms(changes, 8)[0][0] == 8


def test_conflict_header_words():
    changes = file(hunk(1, 1, 1, 1, removed=["a"], added=["b"]), conflicts={0})

    assert _phantoms(changes, 3)[0] == (0, "header", ["conflict", "Drop"], 0)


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


def test_deletion_at_the_start_anchors_at_block_zero():
    changes = file(hunk(1, 1, 0, 0, removed=["x"]))

    assert _phantoms(changes, 5)[0][0] == 0


def test_deletion_in_the_middle_anchors_after_the_line_before():
    changes = file(hunk(5, 2, 3, 0, removed=["x", "y"]))

    assert [row[0] for row in _phantoms(changes, 9)] == [3, 3]


def test_new_file_gives_one_header_at_the_top():
    changes = file(hunk(0, 0, 1, 3, added=["a", "b", "c"]), kind="new")

    assert _phantoms(changes, 3) == [(0, "header", ["Keep", "Drop"], 0)]


def test_deleted_file_gives_header_and_all_removed_lines():
    changes = file(hunk(1, 2, 0, 0, removed=["a", "b"]), kind="deleted")

    assert _phantoms(changes, 0) == [
        (0, "header", ["Keep", "Drop"], 0),
        (0, "removed", ["a", "b"], 0),
    ]


def test_change_block_steps_between_change_starts():
    changes = file(hunk(2, 1, 2, 2, added=["a", "b"]), hunk(9, 1, 10, 1))

    assert [change_block(changes, b, 12, True) for b in (0, 1, 2, 9)] == [1, 9, 9, None]
    assert [change_block(changes, b, 12, False) for b in (0, 1, 2, 10)] == [None, None, 1, 9]


def test_change_block_puts_a_deletion_at_the_end_on_the_last_line():
    changes = file(hunk(9, 1, 8, 0, removed=["gone"]))

    assert change_block(changes, 0, 8, True) == 7


def test_a_notebook_is_shown_by_its_cells_with_every_change_to_decide():
    def book(source, result):
        text = nb_text(("code", "a = 1"), ("code", source), ("code", "c", result), ("code", "d"))
        before, number, after = text.partition('"id": "c2"')[0].rpartition("null")
        return f"{before}{result}{after}" + text[len(before + number + after) :]

    old, new = book("b = 2", "1"), book("b = 3", "2")
    changed, now = notebook_changed(old, new), new.split("\n")
    hunks = [
        hunk(h.old_start, h.old_count, h.new_start, h.new_count, h.removed, now[h.new_start - 1 :][: h.new_count])
        for h in changed.hunks
    ]
    agents = FileChanges("a.ipynb", "modified", tuple(hunks), frozenset())
    view = shown(agents, new)
    lines = view.text.split("\n")
    rows = phantoms(view)
    assert [(lines[block], words) for block, _kind, words, _index in rows] == [
        ("b = 3", ["Keep", "Drop"]), ("b = 3", ["b = 2"]), ("c", ["results of cell 3", "Keep", "Drop"]),
    ]  # fmt: skip
    assert [len(decided) for decided in view.decisions()] == [1, 2]  # its number goes with its results
    assert shown(agents, new.replace("b = 3", "b = 4")).folds == []  # not the text of these changes: nothing is hidden
    hidden = {line for first, count, _ in view.folds for line in range(first, first + count)}
    assert not hidden & {block for block, *_ in rows}
    assert [change_block(view.changes, block, len(lines), True) for block in (0, rows[0][0], rows[2][0])] == [rows[0][0], rows[2][0], None]
    assert hunk_at(view.changes, rows[2][0]) == rows[2][3]


def test_any_other_file_is_shown_as_it_is():
    changes = file(hunk(3, 2, 3, 1, removed=["x", "y"], added=["z"]))
    assert (shown(changes, "a\nb\nz").changes, shown(changes, "a\nb\nz").folds) == (changes, [])
