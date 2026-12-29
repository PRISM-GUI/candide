"""Changes set aside and taken back, on real repositories."""

import functools

import pytest

from candide.plugins.git import Git
from candide.plugins.git_answers import IN_THE_WAY
from candide.plugins.git_log import GitLog
from candide.plugins.git_stash import GitStash, parse_asides
from git_help import commit, git, made, remove_folder, write


@pytest.fixture
def repo(tmp_path):
    return made(tmp_path, a_txt="one\n", b_txt="b\n")


def _status(root):
    return git(root, "status", "--porcelain").split("\n")[:-1]


def test_set_aside_with_a_name_and_taken_back_as_it_was(repo):
    write(repo, a_txt="staged\n")
    git(repo, "add", "a.txt")
    write(repo, a_txt="staged\nnot staged\n", new_txt="new\n")
    before = _status(repo)
    stash = GitStash(Git(repo))
    assert stash.set_aside("--odd: name", new_files=True) == (True, "Set aside: --odd: name")
    assert _status(repo) == []
    (aside,) = stash.list()
    assert aside.name == "--odd: name" and aside.time > 1_000_000_000
    assert "+not staged" in stash.diff(aside.sha) and "+new" in stash.diff(aside.sha)
    assert stash.take_back(aside.sha) == (True, "Taken back")
    assert _status(repo) == before and stash.list() == []


def test_new_files_stay_when_told_so(repo):
    write(repo, a_txt="two\n", new_txt="new\n")
    stash = GitStash(Git(repo))
    assert stash.set_aside("x", new_files=False)[0]
    assert _status(repo) == ["?? new.txt"]
    assert stash.set_aside("x", new_files=False) == (False, "There is no change to set aside")


def test_each_is_known_by_its_hash_not_by_its_place(repo):
    stash = GitStash(Git(repo))
    for name in ("first", "second"):
        write(repo, a_txt=f"{name}\n")
        stash.set_aside(name, new_files=True)
    second, first = stash.list()
    assert (first.name, second.name) == ("first", "second")
    assert stash.drop(first.sha)[0]
    assert stash.list() == [second]
    assert stash.drop(first.sha) == (False, "This is not set aside any more")
    assert stash.take_back(first.sha)[0] is False


def test_a_list_that_git_cannot_do_says_why(repo):
    write(repo, a_txt="two\n")
    GitStash(Git(repo)).set_aside("x", new_files=True)
    remove_folder(repo / ".git")
    with pytest.raises(RuntimeError, match="not a git repository"):
        GitStash(Git(repo)).list()


def test_nothing_is_taken_back_by_halves(repo):
    write(repo, a_txt="two\n", new_txt="new\n")
    stash = GitStash(Git(repo))
    stash.set_aside("x", new_files=True)
    write(repo, new_txt="another\n")
    (aside,) = stash.list()
    assert stash.take_back(aside.sha) == (False, "There is a new.txt here already: rename it or delete it first")
    assert (repo / "a.txt").read_text() == "one\n" and stash.list() == [aside]


def test_what_meets_another_change_is_a_conflict_and_stays_aside(repo):
    write(repo, a_txt="mine\n")
    stash = GitStash(Git(repo))
    stash.set_aside("x", new_files=True)
    commit(repo, "other", a_txt="other\n")
    ok, said = stash.take_back(stash.list()[0].sha)
    assert not ok and said.startswith("There are conflicts") and "stays set aside" in said
    assert len(stash.list()) == 1
    assert [change.kind for change in Git(repo).status().files] == ["conflicted"]


def test_the_texts_of_what_was_set_aside(repo):
    (repo / "sub").mkdir()
    (repo / "sub" / "c.txt").write_text("c\n", newline="\n")
    commit(repo, "sub")
    write(repo, a_txt="two\n", new_txt="new\n")
    (repo / "sub" / "c.txt").write_text("changed\n", newline="\n")
    (repo / "sub" / "[n].txt").write_text("n\n", newline="\n")
    (repo / "b.txt").unlink()
    GitStash(Git(repo)).set_aside("x", new_files=True)
    (aside,) = GitStash(Git(repo)).list()
    assert GitStash(Git(repo)).texts(aside.sha) == {"a.txt": b"two\n", "new.txt": b"new\n", "sub/c.txt": b"changed\n", "sub/[n].txt": b"n\n"}
    assert GitStash(Git(repo)).elsewhere(aside.sha) == []
    assert GitStash(Git(repo / "sub")).texts(aside.sha) == {"c.txt": b"changed\n", "[n].txt": b"n\n"}
    assert GitStash(Git(repo / "sub")).elsewhere(aside.sha) == ["a.txt", "b.txt"]


@pytest.fixture
def two_branches(repo):
    git(repo, "switch", "-c", "fix")
    commit(repo, "fix", b_txt="fixed\n")
    git(repo, "switch", "main")
    return repo


def _go(root, name="fix"):
    return functools.partial(GitLog(Git(root)).switch, name)


def test_changes_are_carried_to_another_branch(two_branches):
    write(two_branches, b_txt="b\nmine\n", a_txt="mine\n")
    assert _go(two_branches)()[1].startswith(IN_THE_WAY)
    git(two_branches, "restore", "b.txt")
    write(two_branches, b_txt="fixed\n")  # the same as there: git refuses, and nothing is in conflict
    ok, _said = GitStash(Git(two_branches)).carry("on the way", _go(two_branches))
    assert ok
    assert git(two_branches, "branch", "--show-current") == "fix\n"
    assert (two_branches / "a.txt").read_text() == "mine\n"
    assert GitStash(Git(two_branches)).list() == []


def test_changes_come_back_when_the_checkout_fails(two_branches):
    write(two_branches, a_txt="mine\n")
    ok, said = GitStash(Git(two_branches)).carry("on the way", _go(two_branches, "nowhere"))
    assert not ok and "nowhere" in said
    assert (two_branches / "a.txt").read_text() == "mine\n"
    assert GitStash(Git(two_branches)).list() == []


def test_the_list_runs_no_program_of_the_repository(repo, tmp_path):
    ran = repo / ".git" / "ran"
    program = repo / ".git" / "program"
    program.write_text(f"#!/bin/sh\ntouch {ran}\n")
    program.chmod(0o755)
    for name in ("gpg.program", "core.fsmonitor", "diff.external"):
        git(repo, "config", name, str(program))
    git(repo, "config", "log.showSignature", "true")
    write(repo, a_txt="two\n")
    stash = GitStash(Git(repo))
    stash.set_aside("x", new_files=True)
    ran.unlink(missing_ok=True)
    stash.diff(stash.list()[0].sha)
    stash.texts(stash.list()[0].sha)
    assert not ran.exists()


def test_a_name_that_git_wrote_itself():
    raw = "a" * 40 + "\x005\0WIP on main: 1234567 fix it\0" + "b" * 40 + "\x006\0On (no branch): x\0"
    assert [aside.name for aside in parse_asides(raw)] == ["1234567 fix it", "x"]
