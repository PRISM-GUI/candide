"""The last commit amended and undone, on real repositories."""

import pytest

from candide.plugins.git import Git
from candide.plugins.git_answers import CONFLICTS
from candide.plugins.git_commits import HARD, MIXED, SOFT, GitCommits, GitMoves, Leaving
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


@pytest.fixture
def side(repo):
    """A branch with a commit of its own; its hash."""
    git(repo, "switch", "-c", "side")
    sha = commit(repo, "aside", s_txt="s\n")
    git(repo, "switch", "main")
    return sha


def test_a_commit_is_copied_then_undone(repo, side):
    moves = GitMoves(Git(repo))
    assert moves.undo(side, 1) == (False, "This commit is not on the branch")
    assert moves.copy(side, 1)[0]
    assert _log(repo) == ["aside", "second", "first"] and (repo / "s.txt").exists()
    copied = git(repo, "rev-parse", "HEAD").strip()
    assert moves.copy(copied, 1) == (False, "This commit is on the branch already")
    assert moves.undo(copied, 1)[0]
    assert _log(repo)[0] == 'Revert "aside"' and not (repo / "s.txt").exists()
    with pytest.raises(ValueError):
        moves.copy("--abort", 1)


def test_a_merge_is_undone_as_what_it_brought(repo, side):
    git(repo, "merge", "--no-ff", "--no-edit", "side")
    assert GitMoves(Git(repo)).undo(git(repo, "rev-parse", "HEAD").strip(), 2)[0]
    assert not (repo / "s.txt").exists()


def test_a_copy_with_conflicts(repo):
    git(repo, "switch", "-c", "side", "HEAD~1")
    sha = commit(repo, "aside", a_txt="other\n")
    git(repo, "switch", "main")
    assert GitMoves(Git(repo)).copy(sha, 1) == (False, CONFLICTS)


def test_tags(repo):
    moves, sha = GitMoves(Git(repo)), git(repo, "rev-parse", "HEAD~1").strip()
    assert moves.tag("v1.0", sha)[0]
    assert git(repo, "rev-parse", "v1.0^{commit}").strip() == sha
    assert not moves.tag("v1.0", sha)[0]
    for name in ("-d", "a b", "x..y", ""):
        assert moves.tag(name, sha) == (False, f"not a tag name: {name!r}")


def test_what_leaves_with_a_reset(repo, side, tmp_path):
    first = git(repo, "rev-parse", "HEAD~1").strip()
    moves = GitMoves(Git(repo))
    commit(repo, "third", c_txt="c\n")
    assert moves.leaving(first) == Leaving(2, 1, False, ())  # "second" is on the branch side too
    git(tmp_path, "init", "--bare", "-b", "main", "server.git")
    git(repo, "remote", "add", "origin", "../server.git")
    git(repo, "push", "-u", "origin", "main")
    write(repo, a_txt="mine\n", new_txt="new\n")
    assert moves.leaving(first) == Leaving(2, 0, True, ("a.txt",))
    (repo / "s.txt").write_text("not git's here, but in the commit\n")
    assert moves.leaving(side).files == ("a.txt", "s.txt")


@pytest.mark.parametrize(
    "how, status, text",
    [(SOFT, "M  a.txt\n", "one\ntwo\n"), (MIXED, " M a.txt\n", "one\ntwo\n"), (HARD, "", "one\n")],
)
def test_resets(repo, how, status, text):
    was = git(repo, "rev-parse", "HEAD").strip()
    ok, said = GitMoves(Git(repo)).reset(git(repo, "rev-parse", "HEAD~1").strip(), how)
    assert ok and was[:10] in said
    assert _log(repo) == ["first"]
    assert git(repo, "status", "--porcelain") == status
    assert (repo / "a.txt").read_text() == text


def test_files_of_the_repository_that_are_not_in_the_folder(repo):
    (repo / "sub").mkdir()
    (repo / "sub" / "x.txt").write_text("x\n")
    commit(repo, "sub")
    write(repo, a_txt="mine\n")
    (repo / "sub" / "x.txt").write_text("mine\n")
    assert Git(repo / "sub").elsewhere("HEAD") == ["a.txt"] and Git(repo).elsewhere("HEAD") == []
