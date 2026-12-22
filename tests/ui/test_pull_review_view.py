from candide.plugins.github_model import Draft, LineComment
from candide.plugins.pull_review import PullFile, PullHunk
from candide.ui.pull_review_view import bars, draft_on_hunk, file_label, place_text, rows_of

CHANGED, GONE = PullHunk(2, 1, 2, 2, ("old",)), PullHunk(5, 2, 5, 0, ("x", "y"))
FILE = PullFile("a.py", "modified", "1\n2\n3\n4\n5\n6\n", (CHANGED, GONE))


def test_rows_place_changes_and_comments():
    left = LineComment("eve", "2026-12-01", "why <!-- hidden --> gone?", "a.py", "LEFT", 6)
    right = Draft("a.py", "RIGHT", 3, "word " * 30)
    rows = rows_of(FILE, [left], [right])
    assert rows.targets == [CHANGED, right, GONE, left]
    assert [(block, kind, tag) for block, kind, _, tag in rows.phantoms] == [
        (1, "header", 0), (1, "removed", 0),
        (3, "header", 1), (3, "header", 1), (3, "header", 1),
        (5, "header", 2), (5, "removed", 2), (5, "header", 3), (5, "header", 3),
    ]
    assert rows.phantoms[2][2] == ["You, not sent:"] and rows.phantoms[7][2] == ["eve, 2026-12-01:"]
    assert "hidden" not in str(rows.phantoms)


def test_bars_labels_and_places():
    assert bars(FILE) == [(1, 2, "modified")]
    assert file_label(FILE, 1) == "a.py (+2 −3, 1 comment)"
    assert file_label(PullFile("b", "new", None, ()), 0) == "b (not text, new)"
    assert file_label(PullFile("run.sh", "modified", "x\n", ()), 0) == "run.sh (its text is the same)"
    assert draft_on_hunk("a.py", CHANGED) == Draft("a.py", "RIGHT", 3, "", 2)
    assert place_text(draft_on_hunk("a.py", GONE)) == "a.py, removed lines 5 to 6"
