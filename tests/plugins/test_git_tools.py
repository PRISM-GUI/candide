"""What agents ask of git, on real repositories."""

import pytest

from candide.core.core import open_workspace
from git_help import commit, git, made, write


@pytest.fixture
def run(tmp_path):
    """(the repository, how a command is run in it, the commands)"""
    root = made(tmp_path / "work", a_txt="1\n2\n3\n4\n5\n6\n")
    core = open_workspace(root)
    yield root, lambda name, /, **given: core.commands.run(name, **given), core.commands
    core.close()


def _staged(root):
    return git(root, "show", ":a.txt")


def test_what_may_ask_the_user(run):
    _root, _run, commands = run
    known = {info.name: info for info in commands.list()}
    assert not known["git.blame"].needs_approval({}) and not known["git.conflicts"].needs_approval({})
    assert not known["git.stash"].needs_approval({}) and not known["git.stash"].needs_approval({"do": "list"})
    assert known["git.stash"].needs_approval({"do": "take_back"}) and known["git.commit"].needs_approval({})
    for name in ("stage", "unstage", "stage_all", "unstage_all", "stage_lines"):  # of this computer, and undone in a click
        assert not known[f"git.{name}"].needs_approval({})
    assert known["git.discard"].needs_approval({})


def test_lines_are_staged_with_what_they_replace(run):
    root, call, _ = run
    write(root, a_txt="one\ntwo\n3\n4\n5\nsix\n")
    assert call("git.stage_lines", path="a.txt", first=2, last=5)[0]
    assert _staged(root) == "1\ntwo\n3\n4\n5\n6\n"
    assert call("git.stage_lines", path="a.txt", first=3, last=5) == (False, "These lines have no change to stage")
    assert call("git.stage_lines", path="a.txt", first=1, last=99)[0]
    assert _staged(root) == "one\ntwo\n3\n4\n5\nsix\n"


@pytest.mark.parametrize("now, first, last, staged", [
    ("1\n2\n5\n6\n", 2, 2, "1\n2\n5\n6\n"),  # what went after line 2
    ("1\n2\n5\n6\n", 3, 3, "1\n2\n5\n6\n"),  # and before line 3
    ("1\n2\n5\n6\n", 1, 1, None),
    ("3\n4\n5\n6\n", 1, 1, "3\n4\n5\n6\n"),
    ("1\n2\n3\n", 3, 3, "1\n2\n3\n"),
    ("1\nx\ny\nz\n3\n4\n5\n6\n", 3, 3, "1\ny\n3\n4\n5\n6\n"),  # three lines instead of one: the one goes too
    ("", 1, 1, ""),
])  # fmt: skip
def test_lines_that_went(run, now, first, last, staged):
    root, call, _ = run
    write(root, a_txt=now)
    ok, _said = call("git.stage_lines", path="a.txt", first=first, last=last)
    assert ok is (staged is not None)
    assert _staged(root) == (staged if staged is not None else "1\n2\n3\n4\n5\n6\n")


def test_only_files_of_the_project(run):
    _root, call, _ = run
    for path in ("../x", "/etc/passwd"):
        with pytest.raises(ValueError):
            call("git.stage_lines", path=path, first=1, last=1)
        with pytest.raises(ValueError):
            call("git.blame", path=path, first=1, last=1)


def test_who_wrote_the_lines(run):
    root, call, _ = run
    write(root, a_txt="1\nmine\n3\n4\n5\n6\n")
    [first, second] = call("git.blame", path="a.txt", first=1, last=2)
    assert (first["author"], first["subject"], second["sha"]) == ("Test", "first", "")


def test_conflicts_say_whose_each_side_is(run):
    root, call, _ = run
    assert call("git.conflicts")["files"] == []
    git(root, "switch", "-c", "fix")
    commit(root, "fix", a_txt="1\nfix\n3\n4\n5\n6\n")
    git(root, "switch", "main")
    commit(root, "main", a_txt="1\nmain\n3\n4\n5\n6\n")
    git(root, "switch", "fix")
    git(root, "rebase", "main", check=False)
    assert call("git.conflicts") == {
        "under_way": "Rebasing fix onto main",
        "above": "theirs (main)",
        "below": "yours (fix)",
        "files": [{"path": "a.txt", "about": "", "conflicts": [{"first_line": 2, "last_line": 6}]}],
    }


def test_changes_are_set_aside_and_taken_back(run):
    root, call, _ = run
    write(root, a_txt="mine\n")
    with pytest.raises(ValueError):
        call("git.stash", do="set_aside")
    with pytest.raises(ValueError):
        call("git.stash", do="drop", sha="x")
    assert call("git.stash", do="set_aside", name="later")[0]
    [aside] = call("git.stash")
    assert aside["name"] == "later" and (root / "a.txt").read_text() != "mine\n"
    assert call("git.stash", do="take_back", sha=aside["sha"])[0]
    assert (root / "a.txt").read_text() == "mine\n" and call("git.stash") == []
