"""What is not committed, and what a branch changes, read for the review tab."""

import os

import pytest

from candide.plugins.changed_files import PullHunk, versions_of, why_no_text
from candide.plugins.git import Git
from candide.plugins.local_review import BRANCH, CHANGES, read_local
from test_github import _git, _git_out

NUMBERS = [f"{n}\n" for n in range(1, 21)]


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "proj"
    (root / "sub").mkdir(parents=True)
    _git(root, "init", "-b", "main")
    for name, value in (("user.name", "me"), ("user.email", "me@example.org"), ("commit.gpgsign", "false")):
        _git(root, "config", name, value)
    (root / "f.txt").write_text("".join(NUMBERS))
    (root / "old.txt").write_text("a\nb\n")
    (root / "sub" / "g.txt").write_text("g\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    return root


def _files(root, what=CHANGES):
    return {file.path: file for file in read_local(root, what).files}


def test_what_is_not_committed_staged_or_not_and_new_files(root):
    (root / "f.txt").write_text("".join(NUMBERS).replace("3\n", "three\n", 1))
    _git(root, "add", "f.txt")
    (root / "f.txt").write_text((root / "f.txt").read_text().replace("15\n", ""))
    (root / "old.txt").unlink()
    (root / "new é.txt").write_text("hello\r\nthere", newline="\n")
    (root / "logo.png").write_bytes(b"\x89PNG\0\1")
    (root / "empty").touch()
    (root / ".gitignore").write_text("ignored\n")
    (root / "ignored").write_text("x")
    before = _git_out(root, "status", "--porcelain")
    files = _files(root)
    assert {path: file.kind for path, file in files.items()} == {
        ".gitignore": "new", "empty": "new", "f.txt": "modified", "logo.png": "new", "new é.txt": "new", "old.txt": "deleted",
    }
    assert files["f.txt"].hunks == (PullHunk(3, 1, 3, 1, ("3",)), PullHunk(15, 1, 14, 0, ("15",)))
    assert "15\n" not in files["f.txt"].text and files["old.txt"].hunks[0].removed == ("a", "b")
    assert files["new é.txt"].text == "hello\nthere" and files["new é.txt"].hunks == (PullHunk(0, 0, 1, 2, ()),)
    assert files["logo.png"].text is None and files["empty"].hunks == ()
    assert _git_out(root, "status", "--porcelain") == before


def test_the_version_tells_whether_anything_changed(root):
    (root / "f.txt").write_text("x\n")
    first = read_local(root, CHANGES)
    assert read_local(root, CHANGES).head == first.head
    (root / "f.txt").write_text("y\n")
    newer = read_local(root, CHANGES)
    assert newer.head != first.head and newer.key == first.key and newer.title == "Uncommitted changes"


def test_a_link_is_read_as_what_it_points_to_never_the_file_there(root, tmp_path):
    (tmp_path / "secret").write_text("password\n")
    os.symlink(tmp_path / "secret", root / "new-link")
    (root / "f.txt").unlink()
    os.symlink(tmp_path / "secret", root / "f.txt")
    files = _files(root)
    assert "password" not in str(files) and files["new-link"].text == str(tmp_path / "secret")


def test_a_project_in_a_folder_of_its_repository_sees_its_own_files(root):
    (root / "f.txt").write_text("x\n")
    (root / "sub" / "g.txt").write_text("x\n")
    (root / "sub" / "h.txt").write_text("x\n")
    assert list(_files(root / "sub")) == ["g.txt", "h.txt"]


def test_before_the_first_commit_every_file_is_new(tmp_path):
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / "a").write_text("a\n")
    _git(tmp_path, "add", "a")
    assert _files(tmp_path)["a"].hunks == (PullHunk(0, 0, 1, 1, ()),)
    with pytest.raises(RuntimeError, match="no commit"):
        read_local(tmp_path, BRANCH)


def test_a_branch_is_read_since_it_left_the_main_one(root):
    _git(root, "checkout", "-b", "feature")
    (root / "f.txt").write_text("".join(NUMBERS[1:]))
    _git(root, "commit", "-am", "less")
    (root / "old.txt").write_text("not committed\n")
    _git(root, "stash")
    _git(root, "checkout", "main")
    (root / "sub" / "g.txt").write_text("moved on\n")
    _git(root, "commit", "-am", "moved on")
    _git(root, "checkout", "feature")
    _git(root, "stash", "pop")
    pull = read_local(root, BRANCH)
    assert [file.path for file in pull.files] == ["f.txt"] and pull.title == "feature, since main"
    assert pull.head == _git_out(root, "rev-parse", "HEAD") and pull.key.endswith("#branch feature")


def test_on_the_main_branch_it_is_what_was_not_pushed(root, tmp_path):
    with pytest.raises(RuntimeError, match="no other branch"):
        read_local(root, BRANCH)
    _git(tmp_path, "init", "--bare", "-b", "main", "remote.git")
    _git(root, "remote", "add", "origin", str(tmp_path / "remote.git"))
    _git(root, "push", "origin", "main")
    assert read_local(root, BRANCH).files == ()
    (root / "f.txt").write_text("x\n")
    _git(root, "commit", "-am", "mine")
    pull = read_local(root, BRANCH)
    assert len(pull.files) == 1 and pull.title == "main, since origin/main"


def test_many_files_take_few_runs_of_git(root, monkeypatch):
    for n in range(150):
        (root / f"n{n:03}.txt").write_text("a\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "many")
    for n in range(150):
        (root / f"n{n:03}.txt").write_text(f"{n}\n")
    runs, run = [], Git._subprocess
    monkeypatch.setattr(Git, "_subprocess", lambda git, argv, *a, **k: runs.append(argv) or run(git, argv, *a, **k))
    files = _files(root)
    assert files["n149.txt"].text == "149\n" and files["n149.txt"].hunks == (PullHunk(1, 1, 1, 1, ("a",)),)
    assert len(files) == 150 and len(runs) < 12


def test_a_line_like_a_diffs_header_is_text(root):
    (root / "f.txt").write_text("diff --git a/x b/x\n@@ -1 +1 @@\n")
    (root / "old.txt").write_text("a\n")
    files = _files(root)
    assert files["f.txt"].hunks == (PullHunk(1, 20, 1, 2, tuple(str(n) for n in range(1, 21))),)
    assert files["old.txt"].hunks == (PullHunk(2, 1, 1, 0, ("b",)),)


def test_a_file_that_becomes_a_link_shows_both(root):
    (root / "f.txt").unlink()
    os.symlink("old.txt", root / "f.txt")
    (root / "old.txt").write_text("a\n")
    files = _files(root)
    assert files["f.txt"].text == "old.txt" and files["f.txt"].hunks[0].removed[0] == "1"
    assert files["old.txt"].hunks == (PullHunk(2, 1, 1, 0, ("b",)),)


def test_too_many_files_are_refused_with_the_likely_reason(root, monkeypatch):
    monkeypatch.setattr("candide.plugins.local_review.MOST_FILES", 3)
    for n in range(4):
        (root / f"n{n}").touch()
    with pytest.raises(RuntimeError, match="4 files .*gitignore"):
        read_local(root, CHANGES)


def test_a_file_that_changes_back_while_it_is_read_does_not_stop_the_review(root, monkeypatch):
    kept = (root / "f.txt").read_text()
    (root / "f.txt").write_text("x\n")
    (root / "old.txt").write_text("a\n")
    run = Git._subprocess

    def meanwhile(git, argv, *a, **k):
        if "-U0" in argv:
            (root / "f.txt").write_text(kept)
        return run(git, argv, *a, **k)

    monkeypatch.setattr(Git, "_subprocess", meanwhile)
    assert _files(root)["old.txt"].hunks == (PullHunk(2, 1, 1, 0, ("b",)),)


def test_a_file_saved_as_it_was_is_no_change(root):
    _git(root, "config", "core.autocrlf", "true")
    (root / "old.txt").write_bytes(b"a\r\nb\r\n")
    (root / "f.txt").write_text((root / "f.txt").read_text())
    (root / "sub" / "g.txt").write_text("x\n")
    assert [path for path, file in _files(root).items() if file.hunks] == ["sub/g.txt"]


def test_a_picture_that_changes_again_is_another_version(root):
    from candide.ui.pull_review_view import digest_of

    (root / "kept.png").write_bytes(b"\0one")
    _git(root, "add", "kept.png")
    _git(root, "commit", "-m", "picture")
    seen = []
    for content in (b"\0two", b"\0three", b"\0three"):
        for name in ("kept.png", "new.png"):
            if (root / name).read_bytes() != content if (root / name).exists() else True:
                (root / name).write_bytes(content)
        pull = read_local(root, CHANGES)
        files = {file.path: file for file in pull.files}
        assert files["kept.png"].text is files["new.png"].text is None
        seen.append((pull.head, digest_of(files["kept.png"]), digest_of(files["new.png"])))
    assert seen[1] == seen[2] and all(one != two for one, two in zip(seen[0], seen[1]))


def test_new_files_too_big_together_are_listed_without_their_text(root, monkeypatch):
    monkeypatch.setattr("candide.plugins.changed_files._MOST_NEW_BYTES", 1000)
    for name, size in (("a_big.txt", 900), ("b_small.txt", 90), ("c_small.txt", 90)):
        (root / name).write_text("x" * size)
    texts = {file.path: file.text for file in read_local(root, CHANGES).files if file.path.endswith("g.txt") or "small" in file.path}
    assert texts == {"a_big.txt": None, "b_small.txt": "x" * 90, "c_small.txt": "x" * 90}
    [big] = [file for file in read_local(root, CHANGES).files if file.path == "a_big.txt"]
    assert big.unread and why_no_text(big) == "read once it is opened, 900 bytes"
    assert versions_of(Git(root), big) == (None, b"x" * 900)


def test_a_file_that_is_not_text_tells_its_two_versions(root, monkeypatch):
    for name in ("kept.png", "gone.png"):
        (root / name).write_bytes(b"\0" * 1500)
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "pictures")
    (root / "kept.png").write_bytes(b"\0\1")
    (root / "gone.png").unlink()
    (root / "new.png").write_bytes(b"\0\2\3")
    before = {file.path: file for file in read_local(root, CHANGES).files}
    _git(root, "checkout", "-b", "more")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "changed")
    for files in (before, _files(root, BRANCH)):
        assert {path: why_no_text(file) for path, file in files.items()} == {
            "kept.png": "not text, 1.5 kB → 2 bytes", "gone.png": "not text, was 1.5 kB", "new.png": "not text, 3 bytes",
        }
        assert {path: versions_of(Git(root), file) for path, file in _files(root, BRANCH).items()} == {
            "kept.png": (b"\0" * 1500, b"\0\1"), "gone.png": (b"\0" * 1500, None), "new.png": (None, b"\0\2\3"),
        }
    monkeypatch.setattr("candide.plugins.changed_files._MAX_BYTES", 1000)
    big = {file.path: file for file in read_local(root, BRANCH).files}["kept.png"]
    assert why_no_text(big).startswith("too big to show") and versions_of(Git(root), big) == (None, b"\0\1")


def test_a_branch_that_is_gone_is_told_from_the_others(root):
    from candide.plugins.local_review import branch_is_gone

    _git(root, "branch", "left")
    commit = _git_out(root, "rev-parse", "HEAD")[:8]
    key = f"{root}#branch "
    gone = branch_is_gone(root, f"{key}shown")
    assert gone(f"{key}merged") and gone(f"{key}deadbeef")
    for other in (f"{key}left", f"{key}{commit}", f"{key}shown", f"{root}#changes", "a/b#9", f"{root}2#branch merged"):
        assert not gone(other)
    assert not branch_is_gone(root.parent, "")(f"{root.parent}#branch merged")  # git does not answer there
