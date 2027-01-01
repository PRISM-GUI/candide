import json
import os
import pathlib
import subprocess
from types import SimpleNamespace

import pytest

from candide.core.code_model import Unavailable
from candide.core.commands import Commands
from candide.core.trust import Trust
from candide.plugins.git_branches import GitBranches
from candide.plugins.git import Git, activate
from candide.plugins.git_log import ChangedPath, GitLog
from candide.plugins.github import GitHub
from candide.plugins.github_model import PrTarget
from candide.agents.worktree import AgentWorktree, unpublished


def _git(root, *args):
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _repo(root, *files):
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    for name, text in files:
        (root / name).write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")


def _by_path(status):
    return {change.path: change for change in status.files}


@pytest.fixture
def clones(tmp_path):
    """A bare remote and two clones of it, a and b, each with an initial commit."""
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    _repo(tmp_path / "seed", ("f.txt", "one\ntwo\n"))
    _git(tmp_path / "seed", "remote", "add", "origin", str(remote))
    _git(tmp_path / "seed", "push", "-u", "origin", "main")
    result = {}
    for name in ("a", "b"):
        _git(tmp_path, "clone", str(remote), str(tmp_path / name))
        _git(tmp_path / name, "config", "user.name", "Test")
        _git(tmp_path / name, "config", "user.email", "test@example.com")
        # A plain `git pull` on diverged branches needs an explicit choice (git >= 2.56).
        _git(tmp_path / name, "config", "pull.rebase", "false")
        result[name] = tmp_path / name
    return result


def test_status_of_an_edit_and_of_an_untracked_file(clones):
    root = clones["a"]
    (root / "f.txt").write_text("one\ntwo\nthree\n")
    (root / "g.txt").write_text("new\n")

    status = Git(root).status()

    assert status.branch == "main"
    assert status.upstream == "origin/main"
    assert status.ahead == 0
    assert status.behind == 0
    files = _by_path(status)
    assert set(files) == {"f.txt", "g.txt"}
    assert files["f.txt"].kind == "modified"
    assert files["f.txt"].index == "."
    assert files["f.txt"].worktree == "M"
    assert files["g.txt"].kind == "untracked"


def test_reading_the_status_never_locks_the_index(clones):
    # git would write there what it learnt, and a commit made elsewhere at that moment would fail
    root = clones["a"]
    os.utime(root / "f.txt", (1_000_000_000, 1_000_000_000))
    before = (root / ".git" / "index").read_bytes()
    assert Git(root).status().files == []
    assert (root / ".git" / "index").read_bytes() == before


def test_head_text(clones):
    git = Git(clones["a"])
    (clones["a"] / "g.txt").write_text("new\n")

    assert git.head_text("f.txt") == "one\ntwo\n"
    assert git.head_text("g.txt") is None  # not in HEAD


def test_head_text_without_a_commit(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    _git(root, "init", "-b", "main")
    (root / "f.txt").write_text("x\n")

    assert Git(root).head_text("f.txt") is None


def test_incoming_after_fetch_and_pull(clones):
    a, b = Git(clones["a"]), Git(clones["b"])
    assert a.incoming() == []
    (clones["b"] / "f.txt").write_text("one\ntwo\nthree\n")
    ok, out = b.stage_all()
    assert ok, out
    ok, out = b.commit("a change from b")
    assert ok, out
    ok, out = b.push()
    assert ok, out

    ok, out = a.fetch()
    assert ok, out
    assert [commit.subject for commit in a.incoming()] == ["a change from b"]

    ok, out = GitBranches(a).pull()
    assert ok, out
    assert a.incoming() == []
    assert (clones["a"] / "f.txt").read_text() == "one\ntwo\nthree\n"


def test_push_without_an_upstream_sets_it(tmp_path):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    root = tmp_path / "repo"
    _repo(root, ("f.txt", "one\n"))
    _git(root, "remote", "add", "origin", str(remote))

    git = Git(root)
    assert git.status().upstream == ""
    ok, out = git.push()

    assert ok, out
    assert git.status().upstream == "origin/main"


def test_a_push_takes_only_a_server_the_project_names(tmp_path):
    """A remote given as an option, or as an address, could name a program to run."""
    root = tmp_path / "repo"
    _repo(root, ("f.txt", "one\n"))
    _git(tmp_path, "init", "--bare", "-b", "main", "server.git")
    _git(root, "remote", "add", "server", "../server.git")
    _git(root, "config", "remote.--all.url", "../server.git")
    ran = tmp_path / "ran"

    for remote in (f"--receive-pack=touch {ran};", f"ext::touch {ran}", "--all", "../server.git", None):
        ok, said = Git(root).push(remote)
        assert not ok and "no server named" in said
    assert not ran.exists()
    assert Git(root).push("server")[0]
    assert Git(root).status().upstream == "server/main"


def test_stage_unstage_stage_all_and_commit(clones):
    root = clones["a"]
    git = Git(root)
    (root / "f.txt").write_text("one\ntwo\nthree\n")
    (root / "g.txt").write_text("new\n")

    ok, out = git.stage("f.txt")
    assert ok, out
    assert _by_path(git.status())["f.txt"].index == "M"

    ok, out = git.unstage("f.txt")
    assert ok, out
    assert _by_path(git.status())["f.txt"].index == "."

    ok, out = git.stage_all()
    assert ok, out
    files = _by_path(git.status())
    assert files["f.txt"].index == "M"
    assert files["g.txt"].kind == "added"

    ok, out = git.commit("two changes")
    assert ok, out
    assert git.status().files == []
    assert [commit.subject for commit in git.outgoing()] == ["two changes"]


def test_unstage_all_leaves_the_work_tree_alone(clones):
    root = clones["a"]
    git = Git(root)
    (root / "f.txt").write_text("one\ntwo\nthree\n")
    (root / "g.txt").write_text("new\n")

    ok, out = git.stage_all()
    assert ok, out
    ok, out = git.unstage_all()
    assert ok, out

    files = _by_path(git.status())
    assert files["f.txt"].index == "."
    assert files["f.txt"].worktree == "M"
    assert files["g.txt"].kind == "untracked"
    assert (root / "f.txt").read_text() == "one\ntwo\nthree\n"
    assert (root / "g.txt").read_text() == "new\n"


def test_stage_all_and_unstage_all_both_cover_the_whole_repository(tmp_path):
    """From a workspace inside the repository, both act on every file, as the Changes tab lists them."""
    root = tmp_path / "repo"
    (root / "sub").mkdir(parents=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "top.txt").write_text("top\n")
    (root / "sub" / "x.txt").write_text("one\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    (root / "top.txt").write_text("top changed\n")
    (root / "sub" / "x.txt").write_text("one changed\n")
    git = Git(root / "sub")

    ok, out = git.stage_all()
    assert ok, out
    staged = {c.path: c for c in Git(root).status().files}
    assert staged["top.txt"].index == "M"
    assert staged["sub/x.txt"].index == "M"

    ok, out = git.unstage_all()
    assert ok, out
    after = {c.path: c for c in Git(root).status().files}
    assert after["sub/x.txt"].index == "."
    assert after["top.txt"].index == "."


def test_unstage_all_before_the_first_commit(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    (root / "a.txt").write_text("a\n")
    git = Git(root)
    ok, out = git.stage_all()
    assert ok, out

    ok, out = git.unstage_all()

    assert ok, out
    assert _by_path(git.status())["a.txt"].kind == "untracked"


def test_discard_restores_a_tracked_file(clones):
    root = clones["a"]
    git = Git(root)
    (root / "f.txt").write_text("one\ntwo\nthree\n")

    ok, out = git.discard("f.txt")

    assert ok, out
    assert (root / "f.txt").read_text() == "one\ntwo\n"
    assert git.status().files == []


def test_ignored_folders_are_one_path_each(clones):
    root = clones["a"]
    (root / ".gitignore").write_text("build/\n*.log\n")
    (root / "build/deep").mkdir(parents=True)
    (root / "build/deep/x.py").write_text("x\n")
    (root / "é.log").write_text("x\n")
    assert sorted(Git(root).ignored()) == ["build/", "é.log"]


def test_discard_deletes_an_untracked_file(clones):
    root = clones["a"]
    git = Git(root)
    (root / "g.txt").write_text("new\n")

    ok, out = git.discard("g.txt")

    assert ok, out
    assert not (root / "g.txt").exists()
    assert git.status().files == []


def test_discard_deletes_an_untracked_folder_git_lists_as_one_entry(clones):
    root = clones["a"]
    git = Git(root)
    (root / "new").mkdir()
    (root / "new" / "a.txt").write_text("new\n")
    [entry] = git.status().files

    ok, out = git.discard(entry.path)

    assert ok, out
    assert not (root / "new").exists()
    assert git.status().files == []


def test_a_conflicting_pull_fails_and_lists_the_conflicted_file(clones):
    a, b = Git(clones["a"]), Git(clones["b"])
    (clones["b"] / "f.txt").write_text("from b\n")
    ok, out = b.stage_all()
    assert ok, out
    ok, out = b.commit("change from b")
    assert ok, out
    ok, out = b.push()
    assert ok, out
    (clones["a"] / "f.txt").write_text("from a\n")
    ok, out = a.stage_all()
    assert ok, out
    ok, out = a.commit("change from a")
    assert ok, out
    ok, out = a.fetch()
    assert ok, out

    ok, out = GitBranches(a).pull()

    assert not ok
    assert "conflicts" in out
    assert _by_path(a.status())["f.txt"].kind == "conflicted"


@pytest.mark.timeout(90)
def test_a_remote_needing_credentials_fails_fast(tmp_path):
    root = tmp_path / "repo"
    _repo(root, ("f.txt", "one\n"))
    _git(root, "remote", "add", "origin", "https://127.0.0.1:9/x.git")

    ok, out = Git(root).fetch()

    assert not ok
    assert "127.0.0.1" in out


def test_diff_of_an_edit_a_staged_file_and_an_untracked_file(clones):
    root = clones["a"]
    git = Git(root)
    (root / "f.txt").write_text("one\ntwo\nthree\n")
    (root / "g.txt").write_text("new\n")

    assert "+three" in git.diff("f.txt")

    ok, out = git.stage("f.txt")
    assert ok, out
    assert "+three" in git.diff("f.txt", staged=True)
    assert git.diff("f.txt") == ""  # nothing unstaged after the stage

    diff = git.diff("g.txt")  # untracked: the whole file as added
    assert "+++ b/g.txt" in diff
    assert "+new" in diff


def test_show_gives_the_commit_diff(clones):
    root = clones["a"]
    git = Git(root)
    (root / "f.txt").write_text("one\ntwo\nthree\n")
    ok, out = git.stage_all()
    assert ok, out
    ok, out = git.commit("a change")
    assert ok, out

    assert "+three" in git.show(git.outgoing()[0].sha)


class _Core:
    def __init__(self, root):
        self.workspace = SimpleNamespace(root=pathlib.Path(root))
        self.commands = Commands()
        self.facts, self.fact_readers = None, {}


def test_a_folder_without_git_registers_nothing(tmp_path):
    core = _Core(tmp_path)

    assert activate(core) is None
    assert core.commands.list() == []


def test_an_untrusted_repository_registers_no_git_command(clones):
    core = _Core(clones["a"])
    assert activate(core) is None
    assert core.commands.list() == []


def test_a_trusted_repository_registers_the_git_commands(clones):
    Trust().trust(clones["a"])
    core = _Core(clones["a"])
    stop = activate(core)
    try:
        names = {info.name for info in core.commands.list()}
        change = {f"change.{name}" for name in ("files", "diff", "text", "order", "comment", "answer", "resolve")}
        assert names == change | {
            "code.interface_changes",
            "git.status",
            "git.fetch",
            "git.pull",
            "git.push",
            "git.stage",
            "git.unstage",
            "git.update_submodules",
            "git.stage_all",
            "git.unstage_all",
            "git.commit",
            "git.discard",
            "git.blame",
            "git.conflicts",
            "git.stash",
            "git.stage_lines",
            "git.log",
            "git.commit_details",
            "git.branch",
            "git.tag",
            "git.delete_on_server",
            "facts.hot_spots",
            "git.churn",
            "facts.notes",
        }
        assert core.commands.run("git.status").branch == "main"
    finally:
        stop()


def test_a_workspace_inside_the_repository_sees_its_own_paths(tmp_path):
    """Opening a subfolder of a repository: paths are the workspace's, files outside are not shown."""
    root = tmp_path / "repo"
    (root / "sub").mkdir(parents=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "top.txt").write_text("top\n")
    (root / "sub" / "x.txt").write_text("one\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    (root / "top.txt").write_text("top changed\n")
    (root / "sub" / "x.txt").write_text("one changed\n")
    git = Git(root / "sub")

    assert [change.path for change in git.status().files] == ["x.txt"]
    assert git.head_text("x.txt") == "one\n"


def test_a_repository_config_cannot_run_programs_through_status_or_diff(tmp_path):
    """Candide runs status and diff by itself on opening a folder: a .git/config that came with
    a folder (an unpacked archive) must not run its programs through them."""
    root = tmp_path / "repo"
    _repo(root, ("f.txt", "one\n"))
    ran = tmp_path / "ran"
    _git(root, "config", "core.fsmonitor", f"touch {ran}; false")
    _git(root, "config", "diff.external", f"touch {ran}; false")
    (root / "f.txt").write_text("two\n")
    git = Git(root)

    assert [change.path for change in git.status().files] == ["f.txt"]
    assert "+two" in git.diff("f.txt")
    assert not ran.exists()


_SIGNED = """tree {tree}
parent {parent}
author A <a@b.c> 1700000000 +0000
committer A <a@b.c> 1700000000 +0000
gpgsig -----BEGIN PGP SIGNATURE-----
 
 x
 -----END PGP SIGNATURE-----

signed
"""


def _out(root, *args, given=None):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True, input=given).stdout.strip()


@pytest.mark.skipif(os.name == "nt", reason="the program is a shell script")
def test_a_repository_config_cannot_run_the_program_that_checks_signatures(tmp_path):
    root, ran = tmp_path / "repo", tmp_path / "ran"
    _repo(root, ("f.txt", "one\n"))
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(root, "remote", "add", "origin", str(root))
    _git(root, "branch", "--set-upstream-to=origin/main")
    (root / "f.txt").write_text("two\n")
    _git(root, "add", "-A")
    commit = _SIGNED.format(tree=_out(root, "write-tree"), parent=_out(root, "rev-parse", "HEAD"))
    _git(root, "update-ref", "HEAD", _out(root, "hash-object", "-t", "commit", "-w", "--stdin", given=commit))
    program = tmp_path / "program"
    program.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    program.chmod(0o755)
    _git(root, "config", "gpg.program", str(program))
    _git(root, "config", "log.showSignature", "true")
    _git(root, "log", "-1")
    assert ran.exists()  # what git does by itself
    ran.unlink()

    git, target = Git(root), PrTarget("origin", "a/b", "a:main", "main", "")
    did = {
        "show": git.show("HEAD"),
        "changed": git.changed_ranges("HEAD"),
        "outgoing": git._log("origin/main..HEAD", 5),
        "proposed": GitHub(root).proposed(target),
        "unpublished": unpublished(AgentWorktree("x", root, "main"), ["origin"]).files,
    }
    assert all(did.values()) and did["proposed"] == ("signed", "")
    assert not ran.exists()


def _hunks(root, ref=""):
    return Git(root).changed_ranges(ref)


def test_changed_ranges_of_the_working_tree_and_an_untracked_file(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\ntwo\nthree\n"))
    (root / "a.py").write_text("one\nTWO\nthree\n")
    (root / "new.py").write_text("x\ny\n")
    hunks = _hunks(root)
    assert [(h.path, h.new_start, h.new_count, h.old_count) for h in hunks] == [
        ("a.py", 1, 1, 1),
        ("new.py", 0, 2, 0),
    ]


def test_changed_ranges_of_a_commit(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\ntwo\n"))
    (root / "a.py").write_text("one\ntwo\nthree\n")
    _git(root, "commit", "-am", "second")
    (root / "a.py").write_text("changed later\n")
    hunks = _hunks(root, "HEAD")
    assert [(h.path, h.new_start, h.new_count, h.old_count) for h in hunks] == [
        ("a.py", 2, 1, 0)
    ]


def test_changed_ranges_of_the_first_commit(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\ntwo\n"))
    assert [(h.path, h.new_count) for h in _hunks(root, "HEAD")] == [("a.py", 2)]


@pytest.mark.parametrize("ref", ["--output=injected", "-p"])
def test_a_ref_that_looks_like_an_option_is_refused(tmp_path, ref):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\n"))
    with pytest.raises(ValueError):
        Git(root).changed_ranges(ref)
    assert not (root / "injected").exists()


def test_changed_ranges_names_with_a_space_and_non_ascii(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a b.py", "one\n"), ("é.py", "one\n"))
    (root / "a b.py").write_text("two\n")
    (root / "é.py").write_text("two\n")
    assert sorted(h.path for h in _hunks(root)) == ["a b.py", "é.py"]


def test_changed_ranges_before_the_first_commit(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-b", "main")
    (root / "staged.py").write_text("a\nb\n")
    (root / "loose.py").write_text("c\n")
    _git(root, "add", "staged.py")
    assert sorted((h.path, h.new_count) for h in _hunks(root)) == [
        ("loose.py", 1),
        ("staged.py", 2),
    ]


def test_changed_ranges_of_an_unknown_ref_raises_instead_of_saying_nothing(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\n"))
    with pytest.raises(Unavailable):
        Git(root).changed_ranges("nosuchref")


def test_changed_ranges_when_git_times_out_raises(tmp_path, monkeypatch):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\n"))
    git = Git(root)
    monkeypatch.setattr(git, "_run", lambda argv, timeout=0: (-1, "", "timed out"))
    with pytest.raises(Unavailable, match="timed out"):
        git.changed_ranges()


def test_a_file_named_head_does_not_hide_the_changes(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("HEAD", "one\n"), ("a.py", "one\n"))
    (root / "a.py").write_text("two\n")
    assert [h.path for h in _hunks(root)] == ["a.py"]


def test_a_revision_range_is_refused_with_a_reason(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\n"))
    with pytest.raises(ValueError, match="range"):
        Git(root).changed_ranges("HEAD~1..HEAD")


def test_an_untracked_symlink_is_not_read(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\n"))
    (tmp_path / "secret.py").write_text("x\ny\n")
    (root / "link.py").symlink_to(tmp_path / "secret.py")
    assert [h.path for h in _hunks(root)] == []


def test_an_untracked_file_over_two_megabytes_is_not_read(tmp_path):
    root = tmp_path / "r"
    _repo(root, ("a.py", "one\n"))
    (root / "big.py").write_text("x\n" * 1_100_000)
    assert [h.path for h in _hunks(root)] == []


def _notebook(source, result=""):
    outputs = [{"name": "stdout", "output_type": "stream", "text": [result]}] if result else []
    cell = {"cell_type": "code", "execution_count": None, "id": "a", "metadata": {}, "outputs": outputs, "source": [source]}
    return json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5})


def test_the_diff_of_a_notebook_is_its_cells(clones):
    root = clones["a"]
    git, file = Git(root), root / "n.ipynb"
    file.write_text(_notebook("one"))
    assert git.diff("n.ipynb").endswith("+# %%\n+one\n")
    git.stage("n.ipynb")
    assert git.diff("n.ipynb", staged=True).endswith("+# %%\n+one\n") and git.diff("n.ipynb") == ""
    git.commit("a notebook")
    file.write_text(_notebook("two"))
    assert git.diff("n.ipynb").endswith(" # %%\n-one\n+two\n") and git.diff("n.ipynb", staged=True) == ""
    git.stage("n.ipynb")
    git.commit("changed")
    log = GitLog(git)
    sha = git._run(["git", "rev-parse", "HEAD"])[1].strip()
    assert log.file_diff(sha, ChangedPath("M", "n.ipynb")).endswith("-one\n+two\n")
    file.write_text("{not a notebook")
    assert "+{not a notebook" in git.diff("n.ipynb")


@pytest.mark.parametrize(
    "name",
    [pytest.param("*", marks=pytest.mark.skipif(os.name == "nt", reason="no file on Windows is named *")), "[f].txt"],
)
def test_a_file_named_like_a_pattern_is_only_itself(tmp_path, name):
    root = tmp_path / "work"
    _repo(root, ("f.txt", "one\n"), (name, "odd\n"))
    git = Git(root)
    for each in ("f.txt", name):
        (root / each).write_text("changed\n")

    assert "f.txt" not in git.diff(name).replace(name, "")
    assert git.stage(name)[0]
    assert {path for path, change in _by_path(git.status()).items() if change.index == "M"} == {name}
    assert git.stage("f.txt")[0] and git.unstage(name)[0]
    assert {path for path, change in _by_path(git.status()).items() if change.index == "M"} == {"f.txt"}
    (root / "f.txt").write_text("again\n")
    assert git.discard(name)[0]
    assert ((root / name).read_text(), (root / "f.txt").read_text()) == ("odd\n", "again\n")


@pytest.mark.skipif(os.name == "nt", reason="no file on Windows is named *")
def test_a_new_file_named_like_a_pattern_is_deleted_alone(tmp_path):
    root = tmp_path / "work"
    _repo(root, ("f.txt", "one\n"))
    for name in ("*", "new.txt"):
        (root / name).write_text("new\n")
    assert not Git(root)._in_index("*")
    assert Git(root).discard("*")[0]
    assert not (root / "*").exists() and (root / "new.txt").exists()


def test_a_hook_of_the_user_may_use_patterns(tmp_path):
    root = tmp_path / "work"
    _repo(root, ("f.txt", "one\n"))
    hook = root / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\ntest \"$(git diff --cached --name-only -- '*.txt')\" = f.txt\n")
    hook.chmod(0o755)
    (root / "f.txt").write_text("two\n")
    git = Git(root)
    assert git.stage("f.txt")[0]
    ok, said = git.commit("second")
    assert ok, said
