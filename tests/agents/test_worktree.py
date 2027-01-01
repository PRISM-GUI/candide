import os
import shutil
import subprocess

import pytest

from candide.agents.worktree import (
    AgentWorktree,
    changed_files,
    create,
    discard,
    leftovers,
    merge,
    unpublished,
)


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
    (root / "a.txt").write_text("one\ntwo\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    return root


@pytest.fixture
def repo(tmp_path):
    return _repo(tmp_path)


def test_create_makes_a_branch_and_folder(repo):
    first = create(repo, "claude")
    second = create(repo, "claude")

    assert first == AgentWorktree(
        "claude-1", repo / ".candide" / "worktrees" / "claude-1", "agent/claude-1"
    )
    assert first.path.is_dir()
    assert (first.path / "a.txt").read_text() == "one\ntwo\n"
    assert second.name == "claude-2"
    assert second.branch == "agent/claude-2"
    assert second.path == repo / ".candide" / "worktrees" / "claude-2"
    assert second.path.is_dir()
    branches = _git(repo, "branch", "--list", "agent/*").stdout
    assert "agent/claude-1" in branches and "agent/claude-2" in branches


def test_leftovers_lists_agent_worktrees_only(repo):
    wt = create(repo, "claude")
    _git(repo, "worktree", "add", "-b", "other", str(repo.parent / "plain"))
    _git(repo, "worktree", "add", "-b", "agent/outside", str(repo.parent / "outside"))

    assert leftovers(repo) == [wt]


def test_merge_commits_leftover_work_then_merges(repo):
    wt = create(repo, "claude")
    (wt.path / "new.txt").write_text("hello\n")
    assert "new.txt" in changed_files(repo, wt)

    ok, message = merge(repo, wt, "session one")

    assert ok, message
    assert (repo / "new.txt").read_text() == "hello\n"
    parents = _git(repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 3
    subjects = _git(repo, "log", "--format=%s", "agent/claude-1").stdout
    assert "agent: session one" in subjects


def test_merge_refused_when_user_changed_the_same_file(repo):
    wt = create(repo, "claude")
    (wt.path / "a.txt").write_text("one\ntwo\nagent\n")
    (repo / "a.txt").write_text("one\ntwo\nuser\n")

    ok, message = merge(repo, wt, "session")

    assert not ok
    assert "a.txt" in message
    assert (repo / "a.txt").read_text() == "one\ntwo\nuser\n"
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_conflict_aborts_and_names_the_files(repo):
    wt = create(repo, "claude")
    (wt.path / "a.txt").write_text("one\ntwo\nagent\n")
    (repo / "a.txt").write_text("one\ntwo\nuser\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "user change")

    ok, message = merge(repo, wt, "session")

    assert not ok
    assert "a.txt" in message
    assert not (repo / ".git" / "MERGE_HEAD").exists()
    assert (repo / "a.txt").read_text() == "one\ntwo\nuser\n"
    assert "<<<<<<<" not in (repo / "a.txt").read_text()


def test_discard_removes_folder_and_branch(repo):
    wt = create(repo, "claude")
    (wt.path / "x.txt").write_text("x\n")

    ok, message = discard(repo, wt)

    assert ok, message
    assert not wt.path.exists()
    assert _git(repo, "branch", "--list", "agent/claude-1").stdout.strip() == ""
    assert leftovers(repo) == []
    assert create(repo, "claude").name == "claude-1"


def test_not_a_repository_raises(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()

    with pytest.raises(ValueError):
        create(plain, "claude")
    assert not (plain / ".candide").exists()


def test_merge_refuses_while_the_user_has_a_merge_in_progress(repo):
    wt = create(repo, "claude")
    (wt.path / "b.txt").write_text("agent\n")
    _git(repo, "checkout", "-b", "side")
    (repo / "a.txt").write_text("side\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "side change")
    _git(repo, "checkout", "main")
    (repo / "a.txt").write_text("main\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-m", "main change")
    merge_run = subprocess.run(
        ["git", "merge", "side"],
        cwd=repo,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    assert merge_run.returncode != 0
    assert (repo / ".git" / "MERGE_HEAD").exists()

    ok, message = merge(repo, wt, "session")

    assert not ok and "merge" in message.lower()
    assert (repo / ".git" / "MERGE_HEAD").exists()
    assert "UU a.txt" in _git(repo, "status", "--porcelain").stdout
    assert "agent: session" not in _git(repo, "log", "--format=%s", wt.branch).stdout


def test_merge_refuses_a_worktree_whose_folder_is_missing(repo):
    wt = create(repo, "claude")
    shutil.rmtree(wt.path)

    assert leftovers(repo) == [wt]
    assert merge(repo, wt, "session") == (
        False,
        "the worktree folder is missing; discard it",
    )


def test_overlap_names_files_with_spaces_unicode_and_trailing_space(repo):
    wt = create(repo, "claude")
    name = "sp ace é.txt"
    padded = "sp ace é.txt " if os.name != "nt" else "sp ace é"  # Windows drops a trailing space
    for path in (wt.path, repo):
        (path / name).write_text("changed\n")
        (path / padded).write_text("changed\n")

    ok, message = merge(repo, wt, "session")

    assert not ok
    assert name in message and padded in message


def test_worktree_under_a_subfolder_compares_repository_top_paths(tmp_path):
    repo = _repo(tmp_path)
    sub = repo / "sub"
    sub.mkdir()
    (sub / "keep.txt").write_text("keep\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "sub")
    wt = create(sub, "claude")
    (wt.path / "sub" / "new.txt").write_text("agent\n")
    (sub / "new.txt").write_text("user\n")

    ok, message = merge(sub, wt, "session")

    assert not ok
    assert "uncommitted changes in: sub/new.txt" in message
    assert (sub / "new.txt").read_text() == "user\n"


def test_candide_folder_gitignore_is_a_star_created_exclusively(repo):
    create(repo, "claude")

    assert (repo / ".candide" / ".gitignore").read_text() == "*\n"
    (repo / ".candide" / ".gitignore").write_text("keep\n")
    create(repo, "claude")
    assert (repo / ".candide" / ".gitignore").read_text() == "keep\n"


def test_discard_removes_a_locked_worktree(repo):
    wt = create(repo, "claude")
    _git(repo, "worktree", "lock", str(wt.path))

    ok, message = discard(repo, wt)

    assert ok, message
    assert not wt.path.exists()
    assert _git(repo, "branch", "--list", wt.branch).stdout.strip() == ""


def test_create_skips_used_branches_and_folders(repo):
    _git(repo, "branch", "agent/claude-1")
    first = create(repo, "claude")
    assert first.name == "claude-2"
    (repo / ".candide" / "worktrees" / "claude-3").mkdir(parents=True)

    second = create(repo, "claude")

    assert second.name == "claude-4"


def test_merge_refused_when_the_user_staged_the_same_file(repo):
    wt = create(repo, "claude")
    (wt.path / "a.txt").write_text("agent\n")
    (repo / "a.txt").write_text("staged\n")
    _git(repo, "add", "a.txt")

    ok, message = merge(repo, wt, "session")

    assert not ok and "a.txt" in message
    assert (repo / "a.txt").read_text() == "staged\n"
    assert _git(repo, "diff", "--cached", "--name-only").stdout.strip() == "a.txt"


def test_merge_refused_when_the_user_has_the_same_untracked_file(repo):
    wt = create(repo, "claude")
    (wt.path / "new.txt").write_text("agent\n")
    (repo / "new.txt").write_text("user\n")

    ok, message = merge(repo, wt, "session")

    assert not ok and "new.txt" in message
    assert (repo / "new.txt").read_text() == "user\n"


def test_unpublished_has_the_commits_new_to_the_remote_and_what_is_not_committed(repo, tmp_path):
    bare = tmp_path / "remote.git"
    _git(repo, "init", "--bare", str(bare))
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "origin", "HEAD:refs/heads/main")
    (repo / "mine.txt").write_text("not pushed\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "mine")
    _git(repo, "remote", "add", "private", str(tmp_path / "private.git"))
    _git(repo, "init", "--bare", str(tmp_path / "private.git"))
    _git(repo, "push", "private", "HEAD:refs/heads/main")  # there, but new to origin
    wt = create(repo, "fake")
    (wt.path / "new.txt").write_text("one\n")
    before = unpublished(wt, ["origin"])
    assert before.files == ("mine.txt", "new.txt")
    assert unpublished(wt, ["origin"]) == before
    (wt.path / "new.txt").write_text("two\n")
    assert unpublished(wt, ["origin"]).files == before.files and unpublished(wt, ["origin"]) != before


def test_the_commits_of_an_agent_are_those_of_its_branch_since_its_base(repo):
    from candide.agents.worktree import commits

    wt = create(repo, "claude")
    assert commits(repo, wt) == []
    (wt.path / "b.txt").write_text("b\n")
    _git(wt.path, "add", "-A")
    _git(wt.path, "commit", "-m", "Add b")
    (wt.path / "c.txt").write_text("c\n")
    _git(wt.path, "add", "-A")
    _git(wt.path, "commit", "-m", "Add c\n\nwith a body")
    found = commits(repo, wt)
    assert [subject for _sha, subject, _time in found] == ["Add c", "Add b"]
    assert all(len(sha) == 40 and when > 0 for sha, _subject, when in found)


def test_a_commit_whose_subject_holds_the_separator_is_listed(repo):
    from candide.agents.worktree import commits

    wt = create(repo, "claude")
    (wt.path / "b.txt").write_text("b\n")
    _git(wt.path, "add", "-A")
    _git(wt.path, "commit", "-m", "Add \x1f b")
    assert [subject for _sha, subject, _time in commits(repo, wt)] == ["Add \x1f b"]


def test_several_agents_start_at_once_from_the_same_work(repo, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from candide.agents import worktree
    from candide.agents.worktree import start_at_work

    write, writing, most = worktree._written, [], []

    def watched(git, head):
        writing.append(head)
        most.append(len(writing))
        try:
            return write(git, head)
        finally:
            writing.pop()

    monkeypatch.setattr(worktree, "_written", watched)

    for index in range(200):
        (repo / f"new{index}.txt").write_text("new\n")
    with ThreadPoolExecutor(6) as pool:
        starts = list(pool.map(start_at_work, [repo] * 12))
    trees = {_git(repo, "rev-parse", f"{start.carried}^{{tree}}").stdout for start in starts}
    assert len(trees) == 1 and all(len(start.files) >= 200 for start in starts)
    assert not list((repo / ".git").glob("candide-carried-index*"))
    assert max(most) == 1  # Windows refuses the same object to two gits at once
