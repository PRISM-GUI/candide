"""What was done to branches and tags, taken back, on real repositories."""

import pytest

from candide.plugins.git import Git
from candide.plugins.git_commits import HARD, MIXED, SOFT, GitMoves
from candide.plugins.git_names import GitNames
from candide.plugins.git_undo import KEEP, GitUndo
from git_help import commit, git, made, write


@pytest.fixture
def repo(tmp_path):
    root = made(tmp_path / "r", a_txt="a\n")
    git(tmp_path, "init", "--bare", "server.git")
    git(root, "remote", "add", "origin", str(tmp_path / "server.git"))
    git(root, "switch", "-c", "fix")
    commit(root, "on fix", b_txt="b\n")
    git(root, "push", "-u", "origin", "fix")
    git(root, "switch", "main")
    commit(root, "on main", c_txt="c\n")
    return root


def _state(root):
    return git(root, "for-each-ref", "--format=%(refname) %(objectname) %(upstream)", "refs/heads", "refs/tags"), git(root, "status", "--porcelain")


def _undone(root, how, action, *args):
    """The state before, and after the action was taken back."""
    before, undo, repo = _state(root), GitUndo(), Git(root)
    assert undo.doing(repo, "it", how, action, *args)[0] and _state(root) != before
    ok, said = undo.take_back(repo, undo.last)
    assert ok and said.startswith("Taken back: it") and undo.last is None
    return before == _state(root)


def test_a_deleted_branch_comes_back_with_what_it_follows(repo):
    names = GitNames(Git(repo))
    assert _undone(repo, KEEP, names.delete, names.going("refs/heads/fix"))


def test_a_deleted_tag_with_a_message_comes_back(repo):
    git(repo, "tag", "-a", "v1", "-m", "one")
    names = GitNames(Git(repo))
    assert _undone(repo, KEEP, names.delete, names.going("refs/tags/v1")) and "one" in git(repo, "tag", "-n", "v1")


@pytest.mark.parametrize("how, back", [(SOFT, SOFT), (MIXED, MIXED), (HARD, KEEP)])
def test_a_reset(repo, how, back):
    sha = git(repo, "rev-parse", "HEAD~1").strip()
    assert _undone(repo, back, GitMoves(Git(repo)).reset, sha, how) and (repo / "c.txt").read_text() == "c\n"


def test_commits_on_no_branch(repo):
    git(repo, "checkout", "--detach")
    was = git(repo, "rev-parse", "HEAD")
    undo = GitUndo()
    assert undo.doing(Git(repo), "Copy", KEEP, GitMoves(Git(repo)).copy, git(repo, "rev-parse", "fix").strip(), 1)[0]
    assert git(repo, "rev-parse", "HEAD") != was
    assert undo.take_back(Git(repo), undo.last)[0] and git(repo, "rev-parse", "HEAD") == was


def test_refused_with_changes_in_the_way_then_done(repo):
    undo = GitUndo()
    undo.doing(Git(repo), "Copy", KEEP, GitMoves(Git(repo)).copy, git(repo, "rev-parse", "fix").strip(), 1)
    write(repo, b_txt="mine\n")
    ok, said = undo.take_back(Git(repo), undo.last)
    assert not ok and "in the way" in said and (repo / "b.txt").read_text() == "mine\n"
    git(repo, "stash")
    assert undo.take_back(Git(repo), undo.last)[0]


def test_not_when_more_was_done_since(repo):
    undo = GitUndo()
    undo.doing(Git(repo), "Copy", KEEP, GitMoves(Git(repo)).copy, git(repo, "rev-parse", "fix").strip(), 1)
    commit(repo, "more", d_txt="d\n")
    was = _state(repo)
    assert undo.take_back(Git(repo), undo.last) == (False, "Not taken back: more was done since (Copy)")
    assert _state(repo) == was and undo.last is None


def test_the_server_has_what_is_taken_back(repo):
    git(repo, "push", "-u", "origin", "main")
    undo = GitUndo()
    undo.doing(Git(repo), "Copy", KEEP, GitMoves(Git(repo)).copy, git(repo, "rev-parse", "fix").strip(), 1)
    git(repo, "push")
    assert "the next push has to replace it there" in undo.take_back(Git(repo), undo.last)[1]


def test_what_changes_nothing_or_fails_is_not_kept(repo):
    undo = GitUndo()
    undo.doing(Git(repo), "x", KEEP, lambda: (True, ""))
    undo.doing(Git(repo), "x", KEEP, GitMoves(Git(repo)).copy, git(repo, "rev-parse", "HEAD").strip(), 1)
    assert undo.last is None
