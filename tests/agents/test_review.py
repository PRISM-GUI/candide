import os
import subprocess

import pytest

from candide.agents.review import (
    changes,
    drop,
    keep,
    keep_all,
    parse_hunks,
)
from candide.agents.worktree import create, merge

LINES = "".join(f"line {n}\n" for n in range(1, 11))


def _git(root, *args):
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "a.txt").write_text(LINES)
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    return root


@pytest.fixture
def repo(tmp_path):
    return _repo(tmp_path)


def _edit(path, name, old, new):
    file = path / name
    file.write_text(file.read_text().replace(old, new))


@pytest.fixture
def agent(repo):
    """Two separate hunks in a.txt: line 2 replaced, line 9 removed."""
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "two\n")
    _edit(wt.path, "a.txt", "line 9\n", "")
    return wt


def test_parse_hunks_of_a_zero_context_diff():
    diff = (
        "diff --git a/f.txt b/f.txt\n"
        "index 1111111..2222222 100644\n"
        "--- a/f.txt\n"
        "+++ b/f.txt\n"
        "@@ -2,0 +3,2 @@\n"
        "+x\n"
        "+y\n"
        "@@ -7,2 +8,0 @@\n"
        "-p\n"
        "-q\n"
        "@@ -9 +8 @@\n"
        "-old\n"
        "+new\n"
        "\\ No newline at end of file\n"
    )

    [(path, kind, hunks)] = parse_hunks(diff)

    assert (path, kind, len(hunks)) == ("f.txt", "modified", 3)
    insertion, deletion, change = hunks
    assert (insertion.old_start, insertion.old_count) == (2, 0)
    assert (insertion.new_start, insertion.new_count) == (3, 2)
    assert insertion.added == ("x", "y") and insertion.removed == ()
    assert (deletion.old_count, deletion.new_count) == (2, 0)
    assert deletion.removed == ("p", "q")
    assert (change.old_count, change.new_count) == (1, 1)
    assert change.added == ("new",)
    assert insertion.patch.startswith("diff --git a/f.txt b/f.txt\n")
    assert "@@ -7,2 +8,0 @@\n-p\n-q\n" in deletion.patch
    assert "+x" not in deletion.patch
    assert change.patch.endswith("\\ No newline at end of file\n")


def test_changes_lists_pending_hunks(repo, agent):
    [file] = changes(repo, agent)

    assert (file.path, file.kind, file.conflicts) == ("a.txt", "modified", frozenset())
    assert [(h.removed, h.added) for h in file.hunks] == [
        (("line 2",), ("two",)),
        (("line 9",), ()),
    ]


def test_uncommitted_and_untracked_agent_files_count(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 1\n", "one\n")
    _git(wt.path, "commit", "-am", "agent work")
    _edit(wt.path, "a.txt", "line 5\n", "five\n")
    (wt.path / "new.txt").write_text("fresh\n")

    files = {f.path: f for f in changes(repo, wt)}

    assert set(files) == {"a.txt", "new.txt"}
    assert len(files["a.txt"].hunks) == 2
    assert files["new.txt"].kind == "new"
    assert files["new.txt"].hunks[0].added == ("fresh",)


def test_keep_applies_one_hunk_only(repo, agent):
    [file] = changes(repo, agent)

    ok, message = keep(repo, agent, file.hunks[1])

    assert ok, message
    assert (repo / "a.txt").read_text() == LINES.replace("line 9\n", "")


def test_kept_hunk_leaves_the_list(repo, agent):
    [file] = changes(repo, agent)
    keep(repo, agent, file.hunks[1])

    [after] = changes(repo, agent)

    assert [h.added for h in after.hunks] == [("two",)]
    assert after.conflicts == frozenset()


def test_keep_in_any_order_lands_each_insertion_right(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "line 2\nA\n")
    _edit(wt.path, "a.txt", "line 8\n", "line 8\nB\n")
    [file] = changes(repo, wt)

    assert keep(repo, wt, file.hunks[1])[0]
    [file] = changes(repo, wt)
    assert keep(repo, wt, file.hunks[0])[0]

    expected = LINES.replace("line 2\n", "line 2\nA\n").replace("line 8\n", "line 8\nB\n")
    assert (repo / "a.txt").read_text() == expected
    assert changes(repo, wt) == []


def test_inserted_blank_line_is_not_mistaken_for_kept(repo):
    (repo / "a.txt").write_text("a\n\nb\nc\n")
    _git(repo, "commit", "-am", "blank")
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "c\n", "c\n\n")

    [file] = changes(repo, wt)

    assert len(file.hunks) == 1 and file.conflicts == frozenset()
    assert keep(repo, wt, file.hunks[0])[0]
    assert (repo / "a.txt").read_text() == "a\n\nb\nc\n\n"
    assert changes(repo, wt) == []


def test_keep_refuses_a_conflict(repo, agent):
    (repo / "a.txt").write_text(LINES.replace("line 2\n", "mine\n"))
    [file] = changes(repo, agent)

    assert file.conflicts == frozenset({0})
    result = keep(repo, agent, file.hunks[0])

    assert result == (False, "you changed these lines too")
    assert (repo / "a.txt").read_text() == LINES.replace("line 2\n", "mine\n")


def test_drop_removes_the_hunk_from_the_worktree(repo, agent):
    [file] = changes(repo, agent)

    ok, message = drop(repo, agent, file.hunks[0])

    assert ok, message
    assert (agent.path / "a.txt").read_text() == LINES.replace("line 9\n", "")
    [after] = changes(repo, agent)
    assert [h.removed for h in after.hunks] == [("line 9",)]


def test_drop_of_a_deletion_puts_the_lines_back_after_an_earlier_change(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "line 2\nextra\n")
    _edit(wt.path, "a.txt", "line 9\n", "")
    [file] = changes(repo, wt)

    assert drop(repo, wt, file.hunks[1])[0]

    assert (wt.path / "a.txt").read_text() == LINES.replace("line 2\n", "line 2\nextra\n")


def test_dropped_hunk_stays_out_after_merge(repo, agent):
    [file] = changes(repo, agent)
    drop(repo, agent, file.hunks[0])

    ok, message = merge(repo, agent, "session")

    assert ok, message
    text = (repo / "a.txt").read_text()
    assert "two" not in text and "line 2" in text and "line 9" not in text


def test_no_newline_at_end_round_trips(repo):
    (repo / "n.txt").write_text("a\nb")
    _git(repo, "add", "n.txt")
    _git(repo, "commit", "-m", "n")
    wt = create(repo, "claude")
    (wt.path / "n.txt").write_text("a\nc")
    [file] = changes(repo, wt)

    ok, message = keep(repo, wt, file.hunks[0])

    assert ok, message
    assert (repo / "n.txt").read_text() == "a\nc"
    assert changes(repo, wt) == []


def test_keep_all_skips_conflicts(repo, agent):
    (repo / "a.txt").write_text(LINES.replace("line 2\n", "mine\n"))

    kept, conflicts = keep_all(repo, agent)

    assert (kept, conflicts) == (1, ["a.txt"])
    expected = LINES.replace("line 2\n", "mine\n").replace("line 9\n", "")
    assert (repo / "a.txt").read_text() == expected


def test_new_and_deleted_files(repo):
    wt = create(repo, "claude")
    (wt.path / "new.txt").write_text("fresh\n")
    (wt.path / "a.txt").unlink()
    files = {f.path: f for f in changes(repo, wt)}

    assert files["new.txt"].kind == "new" and files["a.txt"].kind == "deleted"
    assert keep(repo, wt, files["new.txt"].hunks[0])[0]
    assert keep(repo, wt, files["a.txt"].hunks[0])[0]
    assert (repo / "new.txt").read_text() == "fresh\n"
    assert not (repo / "a.txt").exists()
    assert changes(repo, wt) == []


def test_drop_of_a_new_and_a_deleted_file(repo):
    wt = create(repo, "claude")
    (wt.path / "new.txt").write_text("fresh\n")
    (wt.path / "a.txt").unlink()
    files = {f.path: f for f in changes(repo, wt)}

    assert drop(repo, wt, files["new.txt"].hunks[0])[0]
    assert drop(repo, wt, files["a.txt"].hunks[0])[0]

    assert not (wt.path / "new.txt").exists()
    assert (wt.path / "a.txt").read_text() == LINES
    assert changes(repo, wt) == []


def test_binary_file_is_one_hunkless_change(repo):
    wt = create(repo, "claude")
    (wt.path / "b.bin").write_bytes(b"\x00\x01\x02")

    [file] = changes(repo, wt)
    assert (file.path, file.kind, file.hunks) == ("b.bin", "binary", ())

    assert keep_all(repo, wt) == (1, [])
    assert (repo / "b.bin").read_bytes() == b"\x00\x01\x02"
    assert changes(repo, wt) == []


def test_root_inside_a_subfolder_uses_its_own_paths(repo):
    sub = repo / "sub"
    sub.mkdir()
    (sub / "s.txt").write_text("x\ny\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "sub")
    wt = create(sub, "claude")
    _edit(wt.path / "sub", "s.txt", "y\n", "z\n")
    (wt.path / "outside.txt").write_text("not in sub\n")

    [file] = changes(sub, wt)
    ok, message = keep(sub, wt, file.hunks[0])

    assert file.path == "s.txt"
    assert ok, message
    assert (sub / "s.txt").read_text() == "x\nz\n"
