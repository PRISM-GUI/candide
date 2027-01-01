"""Branches brought together, on real repositories and a server that is a folder."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from candide.plugins.git import Git
from candide.plugins.git_answers import CONFLICTS, IN_THE_WAY, plain
from candide.plugins.git_branches import MERGE, REBASE, GitBranches, WentApart
from candide.plugins.git_log import GitLog
from candide.plugins.git_staging import Staging
from candide.plugins.git_tools import GitTools
from git_help import commit, configured, git, made, without_settings, write


@pytest.fixture(autouse=True)
def no_settings(monkeypatch, tmp_path):
    without_settings(monkeypatch, tmp_path)


@pytest.fixture
def two(tmp_path):
    """Two clones of a server, each with main at the same commit."""
    a = made(tmp_path / "a", a_txt="one\n")
    git(tmp_path, "init", "--bare", "-b", "main", "server.git")
    git(a, "remote", "add", "origin", "../server.git")
    git(a, "push", "-u", "origin", "main")
    git(tmp_path, "clone", "server.git", "b")
    configured(tmp_path / "b")
    return a, tmp_path / "b"


@pytest.fixture
def apart(two):
    """`a` and the server have a commit each that the other has not."""
    a, b = two
    commit(b, "from b", b_txt="b\n")
    git(b, "push")
    commit(a, "from a", c_txt="c\n")
    return a


def _branch(root, name):
    return next(branch for branch in GitLog(Git(root)).branches() if branch.name == name)


def _log(root):
    return git(root, "log", "--format=%s").split("\n")[:-1]


def test_a_pull_during_the_windows_own_fetch(two):
    """Of two fetches at once, git refuses one."""
    a, b = two
    with ThreadPoolExecutor(2) as pool:
        for index in range(15):
            commit(b, f"from b {index}", b_txt=f"{index}\n")
            git(b, "push")
            fetched, pulled = pool.submit(Git(a).fetch), pool.submit(GitBranches(Git(a)).pull, MERGE if index % 2 else "")
            assert fetched.result()[0], fetched.result()
            assert pulled.result()[0], pulled.result()
            assert _log(a)[0] == f"from b {index}"


def test_a_git_older_than_2_29_fetches_and_pulls(two, monkeypatch):
    a, b = two
    commit(b, "from b", b_txt="b\n")
    git(b, "push")
    run = Git._run

    def old(self, argv, *args, **more):
        if "--no-write-fetch-head" in argv:
            return 129, "", "error: unknown option `no-write-fetch-head'\nusage: git fetch [<options>]\n"
        return run(self, argv, *args, **more)

    monkeypatch.setattr(Git, "_run", old)
    assert Git(a).fetch()[0]
    assert Git(a).status().behind == 1
    assert GitBranches(Git(a)).pull()[0] and _log(a)[0] == "from b"


def test_a_pull_that_needs_no_choice(two):
    a, b = two
    commit(b, "from b", b_txt="b\n")
    git(b, "push")
    assert GitBranches(Git(a)).pull()[0]
    assert _log(a) == ["from b", "first"]


def test_a_pull_asks_when_the_branches_went_apart(apart):
    with pytest.raises(WentApart, match="^main and origin/main went apart: 1 commit only here, 1 commit only there$"):
        GitBranches(Git(apart)).pull()
    assert _log(apart) == ["from a", "first"]


def test_a_pull_joins_as_told(apart):
    before = git(apart, "rev-parse", "HEAD").strip()
    assert GitBranches(Git(apart)).pull(MERGE)[0]
    assert _log(apart)[0].startswith("Merge branch 'main'")
    git(apart, "reset", "--hard", before)
    assert GitBranches(Git(apart)).pull(REBASE)[0]
    assert _log(apart) == ["from a", "from b", "first"]


def test_what_was_chosen_for_always_is_kept_by_the_project(apart):
    GitBranches(Git(apart)).always(REBASE)
    assert git(apart, "config", "--local", "pull.rebase").strip() == "true"
    assert GitBranches(Git(apart)).pull()[0]
    assert _log(apart) == ["from a", "from b", "first"]


def test_an_agent_is_told_to_ask(apart):
    class Core:
        class commands:
            command = staticmethod(lambda name, **_how: lambda function: function)

    tools = GitTools(Core, Git(apart), Staging(Core, Git(apart)))
    ok, said = tools.pull()
    assert not ok and 'call git.pull with how="merge" or how="rebase"' in said
    with pytest.raises(ValueError):
        tools.pull("--force")
    assert tools.pull("merge")[0]


def test_a_pull_without_a_server(tmp_path):
    root = made(tmp_path / "alone", a_txt="a\n")
    assert GitBranches(Git(root)).pull() == (False, "This branch is not on a server yet: push it first")


def test_merge_and_rebase_of_branches(two):
    a, _b = two
    git(a, "switch", "-c", "fix")
    commit(a, "fix", f_txt="f\n")
    git(a, "switch", "main")
    commit(a, "more", m_txt="m\n")
    branches = GitBranches(Git(a))
    assert branches.merge(_branch(a, "fix"))[0]
    assert _log(a)[0] == "Merge branch 'fix'"
    git(a, "reset", "--hard", "HEAD~1")
    git(a, "switch", "fix")
    assert branches.pushed_since(_branch(a, "main")) == 0
    assert branches.rebase(_branch(a, "main"))[0]
    assert _log(a) == ["fix", "more", "first"]


def test_a_tag_or_a_server_with_the_branchs_name_is_not_taken_for_it(two):
    a, _b = two
    git(a, "switch", "-c", "fix")
    commit(a, "the branch", f_txt="f\n")
    git(a, "switch", "-c", "side", "main")
    git(a, "tag", "fix", commit(a, "the tag", t_txt="t\n"))
    git(a, "update-ref", "refs/heads/origin/new", "HEAD")  # a local branch named like a server's
    git(a, "update-ref", "refs/remotes/origin/new", "refs/heads/fix")
    git(a, "switch", "main")
    fix = _branch(a, "fix")
    branches = GitBranches(Git(a))
    commit(a, "more", m_txt="m\n")

    assert branches.merge(fix)[0]
    assert _log(a)[0] == "Merge branch 'fix'"
    assert (a / "f.txt").exists() and not (a / "t.txt").exists()

    git(a, "reset", "--hard", "HEAD~1")
    assert branches.pushed_since(fix) == 0
    assert branches.rebase(fix)[0]
    assert _log(a) == ["more", "the branch", "first"]

    (new,) = [branch for branch in GitLog(Git(a)).branches() if branch.name == "origin/new" and branch.remote]
    assert GitLog(Git(a)).track(new)[0]
    assert git(a, "branch", "--show-current") == "new\n"
    assert _log(a) == ["the branch", "first"]
    assert branches.merge(_branch(a, "side"))[0]
    assert _log(a)[0] == "Merge branch 'side' into new"


def test_a_rebase_counts_what_the_server_has(two):
    a, _b = two
    git(a, "switch", "-c", "fix")
    commit(a, "one", f_txt="1\n")
    git(a, "push", "-u", "origin", "fix")
    commit(a, "two", f_txt="2\n")
    git(a, "switch", "main")
    commit(a, "more", m_txt="m\n")
    git(a, "switch", "fix")
    assert GitBranches(Git(a)).pushed_since(_branch(a, "main")) == 1


def test_a_merge_with_changes_in_the_way_or_with_conflicts(two):
    a, _b = two
    git(a, "switch", "-c", "fix")
    commit(a, "fix", a_txt="fix\n")
    git(a, "switch", "main")
    write(a, a_txt="mine\n")
    branches = GitBranches(Git(a))
    assert branches.merge(_branch(a, "fix")) == (False, f"{IN_THE_WAY}: a.txt")
    assert branches.rebase(_branch(a, "fix")) == (False, IN_THE_WAY)
    commit(a, "mine")
    assert branches.merge(_branch(a, "fix")) == (False, CONFLICTS)
    assert branches.merge(_branch(a, "fix"))[1].startswith("Something is under way")


def test_a_push_replaces_only_what_was_here(two):
    a, b = two
    commit(a, "typo", a_txt="two\n")
    git(a, "push")
    git(a, "commit", "--amend", "-m", "no typo")
    branches = GitBranches(Git(a))
    there = branches.replaced()
    assert (there.upstream, there.commits) == ("origin/main", 1)
    assert branches.replace(there)[0]
    assert git(a, "log", "-1", "--format=%s", "origin/main") == "no typo\n"
    assert branches.replaced() is None

    git(a, "commit", "--amend", "-m", "again")
    there = branches.replaced()
    git(b, "fetch")
    git(b, "reset", "--hard", "origin/main")
    commit(b, "from b", b_txt="b\n")
    git(b, "push")
    git(a, "fetch")  # as the window does by itself: the lease is on what the user was asked about
    assert branches.replace(there) == (False, "The server has commits that are not here: pull first")
    assert git(b, "ls-remote", "origin", "main").split()[0] == git(b, "rev-parse", "HEAD").strip()


def test_what_others_pushed_is_not_replaced(apart):
    git(apart, "fetch")
    assert GitBranches(Git(apart)).replaced() is None
    assert Git(apart).push() == (False, "The server has commits that are not here: pull first")


def test_an_answer_with_nothing_better_to_say():
    assert plain("fatal: no such thing\n") == "fatal: no such thing\n"
