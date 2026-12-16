import os
import subprocess

import pytest

from candide.agents.worktree import (
    AgentWorktree,
    changed_files,
    create,
    discard,
    leftovers,
    merge,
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
