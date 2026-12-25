"""Branches and tags renamed, deleted and sent, on real repositories and a server that is a folder."""

import pytest

from candide.core.core import open_workspace
from candide.plugins.git import Git
from candide.plugins.git_names import GitNames, going_words
from git_help import commit, configured, git, made, without_settings


@pytest.fixture(autouse=True)
def no_settings(monkeypatch, tmp_path):
    without_settings(monkeypatch, tmp_path)


@pytest.fixture
def repo(tmp_path):
    """main is on a server; fix has a commit more, on the server too; mine has two that are nowhere else."""
    root = made(tmp_path / "work", a_txt="one\n")
    git(tmp_path, "init", "--bare", "-b", "main", "server.git")
    git(root, "remote", "add", "origin", "../server.git")
    git(root, "push", "-u", "origin", "main")
    git(root, "switch", "-c", "fix")
    commit(root, "the fix", f_txt="f\n")
    git(root, "push", "-u", "origin", "fix")
    git(root, "switch", "-c", "mine")
    commit(root, "mine 1", m_txt="1\n")
    commit(root, "mine 2", m_txt="2\n")
    git(root, "switch", "main")
    return root


def _branches(root, *where):
    return git(root, "for-each-ref", "--format=%(refname:short)", *(where or ["refs/heads"])).split()


def _server(root):
    return root.parent / "server.git"


def test_what_a_deletion_loses(repo):
    names = GitNames(Git(repo))
    kept, lost = names.going("refs/heads/fix"), names.going("refs/heads/mine")
    assert kept.only_here == 0 and going_words(kept).startswith("No commit is lost")
    assert (lost.only_here, lost.last) == (2, "mine 2")
    assert "2 of its commits are nowhere else" in going_words(lost)
    git(repo, "tag", "v1", "mine~1")
    assert names.going("refs/heads/mine").only_here == 1
    git(repo, "branch", "-D", "mine")
    assert names.going("refs/tags/v1").only_here == 1


def test_a_branch_is_deleted_and_can_be_brought_back(repo):
    names = GitNames(Git(repo))
    going = names.going("refs/heads/mine")
    ok, said = names.delete(going)
    assert ok and f"It was at {going.sha[:10]}" in said
    assert _branches(repo) == ["fix", "main"]
    git(repo, "branch", "mine", going.sha[:10])


def test_a_branch_that_moved_is_not_deleted(repo):
    names = GitNames(Git(repo))
    going = names.going("refs/heads/mine")
    git(repo, "branch", "-f", "mine", "main")
    assert names.delete(going) == (False, "mine changed meanwhile: look again")


def test_a_branch_checked_out_is_neither_deleted_nor_renamed_elsewhere(repo):
    names = GitNames(Git(repo))
    assert names.delete(names.going("refs/heads/main")) == (False, "main is checked out: check out another branch first")
    git(repo, "worktree", "add", "../aside", "fix")
    for ok, said in (names.delete(names.going("refs/heads/fix")), names.rename_branch("fix", "better")):
        assert not ok and "is checked out in " in said and "aside" in said
    assert "fix" in _branches(repo)


def test_a_renamed_branch_is_pushed_under_its_new_name(repo):
    names = GitNames(Git(repo))
    git(repo, "switch", "fix")
    ok, said = names.rename_branch("fix", "better")
    assert ok and "The server still has fix" in said
    assert _branches(repo) == ["better", "main", "mine"]
    assert Git(repo).push()[0]
    assert _branches(_server(repo)) == ["better", "fix", "main"]
    assert Git(repo).status().upstream == "origin/better"


@pytest.mark.parametrize("name", ["main", "-D", "a b", "HEAD", "x..y", ""])
def test_a_name_that_cannot_be(repo, name):
    assert not GitNames(Git(repo)).rename_branch("fix", name)[0]
    assert _branches(repo) == ["fix", "main", "mine"]


def test_the_servers_branch_is_deleted(repo):
    names = GitNames(Git(repo))
    there = names.branch_there("fix")
    assert there == names.remote_branch("refs/remotes/origin/fix") and not names.is_main(there)
    assert names.is_main(names.branch_there("main")) and names.branch_there("mine") is None
    assert names.delete_there(there)[0]
    assert _branches(_server(repo)) == ["main"] and "origin/fix" not in _branches(repo, "refs/remotes")


def _another_clone(repo):
    other = repo.parent / "other"
    git(repo.parent, "clone", "server.git", "other")
    configured(other)
    git(other, "switch", "fix")
    return other


def test_what_others_pushed_meanwhile_stays_on_the_server(repo):
    other = _another_clone(repo)
    commit(other, "theirs", t_txt="t\n")
    git(other, "push")
    names = GitNames(Git(repo))
    ok, said = names.delete_there(names.branch_there("fix"))
    assert not ok and said == "fix has moved on origin: fetch, and look at it first"
    assert _branches(_server(repo)) == ["fix", "main"]


def test_a_branch_the_server_deleted_already_is_forgotten_here(repo):
    git(_server(repo), "branch", "-D", "fix")
    names = GitNames(Git(repo))
    assert names.delete_there(names.branch_there("fix")) == (True, "origin has no fix any more")
    assert "origin/fix" not in _branches(repo, "refs/remotes")


def test_a_branch_that_follows_another_has_none_of_its_own_there(repo):
    git(repo, "branch", "--track", "work", "origin/main")
    assert GitNames(Git(repo)).branch_there("work") is None


def test_tags_are_sent_one_or_all_and_deleted_on_both_sides(repo):
    names = GitNames(Git(repo))
    for tag, where in (("v1", "main"), ("v2", "fix"), ("v3", "mine")):
        git(repo, "tag", tag, where)
    assert names.tag_there("v1") is None
    assert names.push_tag("v1") == (True, "Sent v1 to origin")
    assert sorted(names.new_tags()) == ["v2", "v3"]
    assert names.push_tags(["v2", "v3"]) == (True, "Sent v2, v3 to origin")
    assert names.new_tags() == [] and git(_server(repo), "tag").split() == ["v1", "v2", "v3"]
    assert names.delete(names.going("refs/tags/v1"))[0]
    assert names.delete_there(names.tag_there("v1"))[0]
    assert git(repo, "tag").split() == git(_server(repo), "tag").split() == ["v2", "v3"]


def test_a_tag_the_server_has_elsewhere_is_not_replaced(repo):
    names = GitNames(Git(repo))
    git(repo, "tag", "v1", "main")
    names.push_tag("v1")
    git(repo, "tag", "-f", "v1", "fix")
    ok, said = names.push_tag("v1")
    assert not ok and said == "origin has another tag of this name: it stays as it is there"


def test_without_a_server(tmp_path):
    root = made(tmp_path / "alone", a_txt="a\n")
    git(root, "tag", "v1")
    names = GitNames(Git(root))
    assert names.push_tag("v1") == (False, "This project has no server (git remote add)")
    assert names.tag_there("v1") is None


@pytest.fixture
def call(repo):
    core = open_workspace(repo)
    yield lambda name, /, **given: core.commands.run(name, **given), {info.name: info for info in core.commands.list()}
    core.close()


def test_agents_ask_and_never_lose_commits_unsaid(repo, call):
    run, known = call
    branch, tag, there = (known[f"git.{name}"] for name in ("branch", "tag", "delete_on_server"))
    assert not branch.needs_approval({}) and not tag.needs_approval({"do": "list"})
    assert branch.needs_approval({"do": "delete"}) and tag.needs_approval({"do": "push"}) and there.always_asks
    assert {"name": "fix", "current": False, "on_server_only": False, "subject": "the fix"} in run("git.branch")
    ok, said = run("git.branch", do="delete", name="mine")
    assert not ok and "2 of its commits are nowhere else" in said and "lose_commits" in said
    assert "mine" in _branches(repo)
    assert run("git.branch", do="delete", name="mine", lose_commits=True)[0]
    assert run("git.branch", do="rename", name="fix", new_name="better")[0]
    assert _branches(repo) == ["better", "main"]


def test_agents_and_tags(repo, call):
    run, _known = call
    git(repo, "tag", "v1", "mine")
    git(repo, "branch", "-D", "mine")
    assert run("git.tag") == ["v1"]
    assert not run("git.tag", do="delete", name="v1")[0]
    assert run("git.tag", do="push", name="v1")[0]
    assert run("git.tag", do="push_all") == (True, "The server has every tag already")
    assert run("git.delete_on_server", kind="tag", name="v1")[0]
    assert run("git.delete_on_server", kind="branch", name="fix")[0]
    assert run("git.delete_on_server", kind="branch", name="main") == (False, "main is the server's main branch: it stays")
    assert run("git.tag", do="delete", name="v1", lose_commits=True)[0] and run("git.tag") == []
    with pytest.raises(ValueError):
        run("git.tag", do="burn", name="v1")
