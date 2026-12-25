"""The last commit amended and undone, on real repositories."""

import pytest

from candide.plugins.git import Git
from candide.plugins.git_commits import GitCommits
from git_help import commit, git, made, write


@pytest.fixture
def repo(tmp_path):
    made(tmp_path / "work", a_txt="one\n")
    commit(tmp_path / "work", "second\n\nwith a body", a_txt="one\ntwo\n")
    return tmp_path / "work"


def _log(repo):
    return git(repo, "log", "--format=%s").split("\n")[:-1]


def test_the_last_commit_takes_what_is_staged_and_another_message(repo):
    commits = GitCommits(Git(repo))
    last = commits.last()
    assert (last.message, last.subject, last.pushed) == ("second\n\nwith a body", "second", False)
    write(repo, b_txt="b\n")
    git(repo, "add", "b.txt")
    assert commits.amend("better\n\n# not a comment", last)[0]
    assert _log(repo) == ["better", "first"]
    assert git(repo, "log", "-1", "--format=%B").strip() == "better\n\n# not a comment"
    assert "b.txt" in git(repo, "show", "--stat")


def test_a_commit_made_meanwhile_is_not_the_one_amended(repo):
    commits = GitCommits(Git(repo))
    last = commits.last()
    commit(repo, "third")
    assert commits.amend("better", last) == (False, "Another commit was made meanwhile: nothing was amended")
    assert commits.undo(last)[0] is False
    assert _log(repo) == ["third", "second", "first"]


def test_undone_its_changes_are_staged_down_to_the_first_commit(repo):
    commits = GitCommits(Git(repo))
    assert commits.undo(commits.last())[0]
    assert _log(repo) == ["first"]
    assert git(repo, "diff", "--cached", "--name-only") == "a.txt\n"
    assert commits.undo(commits.last())[0]
    assert git(repo, "status", "--porcelain") == "A  a.txt\n"
    assert commits.last() is None


def test_a_merge_is_not_undone(repo):
    git(repo, "switch", "-c", "side", "HEAD~1")
    commit(repo, "side", b_txt="b\n")
    git(repo, "switch", "main")
    git(repo, "merge", "--no-edit", "side")
    commits = GitCommits(Git(repo))
    ok, said = commits.undo(commits.last())
    assert not ok and "is a merge" in said


def test_a_pushed_commit_is_known(repo, tmp_path):
    git(tmp_path, "init", "--bare", "-b", "main", "server.git")
    git(repo, "remote", "add", "origin", "../server.git")
    git(repo, "push", "-u", "origin", "main")
    commits = GitCommits(Git(repo))
    assert commits.last().pushed
    commit(repo, "third")
    assert not commits.last().pushed


def test_a_hook_that_refuses_keeps_the_commit(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'no spaces at the ends'\nexit 1\n")
    hook.chmod(0o755)
    commits = GitCommits(Git(repo))
    ok, said = commits.amend("better", commits.last())
    assert not ok and "no spaces at the ends" in said
    assert _log(repo) == ["second", "first"]
