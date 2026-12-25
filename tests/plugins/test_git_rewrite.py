"""Commits of a branch given another message, joined, moved and taken out, on real repositories."""

import pytest

from candide.plugins.git import Git
from candide.plugins.git_answers import CONFLICTS, IN_THE_WAY
from candide.plugins.git_ongoing import GitOngoing
from candide.plugins.git_rewrite import JOIN, MESSAGE, NEWER, OLDER, REMOVE, GitRewrite
from git_help import commit, git, made, write


@pytest.fixture
def repo(tmp_path):
    """first, a, b, c: each with a file of its own."""
    root = made(tmp_path / "a folder's", first_txt="1\n")
    for name in "abc":
        commit(root, f"{name}\n\nwhy {name}", **{f"{name}_txt": f"{name}\n"})
    return root


def _log(repo):
    return git(repo, "log", "--format=%s").split()


def _at(repo, subject):
    return git(repo, "log", "--format=%H", f"--grep=^{subject}$").strip()


def _rewrite(repo, action, subject, message=""):
    rewrite = GitRewrite(Git(repo))
    plan = rewrite.plan(_at(repo, subject), action)
    return (False, plan) if isinstance(plan, str) else rewrite.do(plan, message or plan.message)


@pytest.mark.parametrize("subject", ["first", "b", "c"])
def test_another_message_and_the_rest_stays(repo, subject):
    was = git(repo, "rev-parse", "HEAD").strip()
    ok, said = _rewrite(repo, MESSAGE, subject, "better\n\n# not a comment\nit's \"so\"")
    assert ok and was[:10] in said
    assert _log(repo) == ["better" if each == subject else each for each in ("c", "b", "a", "first")]
    assert git(repo, "log", "-1", "--format=%B", _at(repo, "better")).strip() == "better\n\n# not a comment\nit's \"so\""
    assert git(repo, "diff", was, "HEAD") == "" == git(repo, "status", "--porcelain")


def test_joined_with_the_one_before(repo):
    plan = GitRewrite(Git(repo)).plan(_at(repo, "b"), JOIN)
    assert plan.message == "a\n\nwhy a\n\nb\n\nwhy b" and plan.pushed is False
    assert GitRewrite(Git(repo)).do(plan, "both")[0]
    assert _log(repo) == ["c", "both", "first"]
    assert git(repo, "show", "--name-only", "--format=", _at(repo, "both")).split() == ["a.txt", "b.txt"]
    assert _rewrite(repo, JOIN, "both", "all")[0] and _log(repo) == ["c", "all"]


def test_several_joined_whichever_is_named_first(repo):
    rewrite = GitRewrite(Git(repo))
    plan = rewrite.plan_join(_at(repo, "c"), _at(repo, "a"))
    assert plan == rewrite.plan_join(_at(repo, "a"), _at(repo, "c")) and plan.joined == 3
    assert plan.message == "a\n\nwhy a\n\nb\n\nwhy b\n\nc\n\nwhy c"
    was = git(repo, "rev-parse", "HEAD").strip()
    assert rewrite.do(rewrite.plan_join(_at(repo, "a"), _at(repo, "b")), "a and b")[0]
    assert _log(repo)[0] == "c" and git(repo, "log", "--format=%s").splitlines()[1:] == ["a and b", "first"]
    assert git(repo, "diff", was, "HEAD") == ""
    git(repo, "switch", "-c", "side", "HEAD~1")
    commit(repo, "side", d_txt="d\n")
    assert rewrite.plan_join(git(repo, "rev-parse", "HEAD").strip(), was) in ("They are not both on the branch", "This commit is not on the branch")
    assert rewrite.plan_join(_at(repo, "side"), _at(repo, "side")) == "It takes two commits"


def test_moved_and_taken_out(repo):
    assert _rewrite(repo, OLDER, "c")[0] and _log(repo) == ["b", "c", "a", "first"]
    assert _rewrite(repo, NEWER, "a")[0] and _log(repo) == ["b", "a", "c", "first"]
    assert _rewrite(repo, REMOVE, "a")[0] and _log(repo) == ["b", "c", "first"]
    assert _rewrite(repo, REMOVE, "b")[0] and _log(repo) == ["c", "first"]
    assert not (repo / "b.txt").exists() and git(repo, "status", "--porcelain") == ""


def test_what_cannot_be_done_is_said(repo):
    assert _rewrite(repo, JOIN, "first") == (False, "It is the first commit: there is none before it")
    assert _rewrite(repo, OLDER, "first") == (False, "It is the first commit: there is none before it")
    assert _rewrite(repo, NEWER, "c") == (False, "It is the last commit: there is none after it")
    git(repo, "switch", "-c", "side", "HEAD~2")
    commit(repo, "aside")
    assert _rewrite(repo, MESSAGE, "aside", " \n") == (False, "A commit needs a message")
    aside = _at(repo, "aside")
    git(repo, "switch", "main")
    assert GitRewrite(Git(repo)).plan(aside, MESSAGE) == "This commit is not on the branch"
    git(repo, "merge", "--no-edit", "side")
    said = "There is a merge from this commit on: git would take its history apart"
    assert GitRewrite(Git(repo)).plan(_at(repo, "b"), REMOVE) == said


def test_the_only_commit_stays(tmp_path):
    root = made(tmp_path / "one", a_txt="a\n")
    assert _rewrite(root, REMOVE, "first") == (False, "It is the only commit")


def test_a_commit_made_meanwhile_changes_nothing(repo):
    rewrite = GitRewrite(Git(repo))
    plan = rewrite.plan(_at(repo, "b"), REMOVE)
    commit(repo, "late")
    assert rewrite.do(plan) == (False, "Another commit was made meanwhile: nothing was changed")
    assert _log(repo) == ["late", "c", "b", "a", "first"]


def test_changes_that_are_not_committed_are_in_the_way(repo):
    write(repo, a_txt="changed\n")
    ok, said = _rewrite(repo, REMOVE, "b")
    assert not ok and said.startswith(IN_THE_WAY) and _log(repo)[0] == "c"
    assert (repo / "a.txt").read_text() == "changed\n"


def test_conflicts_are_left_to_solve_and_can_be_given_up(repo):
    commit(repo, "d", c_txt="d\n")
    ok, said = _rewrite(repo, REMOVE, "c")
    assert (ok, said) == (False, CONFLICTS)
    ongoing = GitOngoing(Git(repo))
    assert ongoing.now("main").kind == "rebase"
    assert ongoing.abort(ongoing.now("main"))[0] and _log(repo) == ["d", "c", "b", "a", "first"]


def test_what_the_server_has_is_known(repo, tmp_path):
    git(tmp_path, "init", "--bare", "-b", "main", "server")
    git(repo, "remote", "add", "origin", str(tmp_path / "server"))
    git(repo, "push", "-u", "origin", "HEAD~1:refs/heads/main")
    rewrite = GitRewrite(Git(repo))
    assert rewrite.plan(_at(repo, "b"), MESSAGE).pushed is True
    assert rewrite.plan(_at(repo, "c"), MESSAGE).pushed is False
    assert rewrite.plan(_at(repo, "c"), JOIN).pushed is True


def test_the_users_settings_of_rebase_do_not_change_it(repo):
    for name, value in (("autoSquash", "true"), ("missingCommitsCheck", "error"), ("rebaseMerges", "true"), ("updateRefs", "true")):
        git(repo, "config", f"rebase.{name}", value)
    git(repo, "branch", "kept", "HEAD~1")
    commit(repo, "fixup! a", d_txt="d\n")
    assert _rewrite(repo, REMOVE, "b")[0]
    assert git(repo, "log", "--format=%s").splitlines() == ["fixup! a", "c", "a", "first"]
    assert git(repo, "log", "-1", "--format=%s", "kept").strip() == "b"
