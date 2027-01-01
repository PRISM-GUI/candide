"""The commit an agent asks for, on real repositories."""

import pytest

from candide.core.commands import CALLER
from candide.core.core import open_workspace
from git_help import git, made, write


@pytest.fixture
def repo(tmp_path):
    root = made(tmp_path / "work", a_txt="1\n", b_txt="1\n", c_txt="1\n")
    core = open_workspace(root)
    before = CALLER.set(7)
    yield root, core.commands
    CALLER.reset(before)
    core.close()


def _asked(commands, **given):
    """What the user reads, then what is done once they agreed."""
    info = next(each for each in commands.list() if each.name == "git.commit")
    return info.shown(given), lambda: commands.run("git.commit", **given)


def _last(root):
    return git(root, "show", "--format=%s", "--name-only", "HEAD").split()


def test_one_question_says_the_message_the_files_and_what_changed(repo):
    root, commands = repo
    write(root, a_txt="2\n", new_txt="new\n")
    shown, go = _asked(commands, message="change", paths=["a.txt", "new.txt"])
    assert shown["message"] == "change" and shown["files"] == "M a.txt\nA new.txt"
    assert "+2" in shown["diff"] and "+new" in shown["diff"]
    assert go()[0] and _last(root) == ["change", "a.txt", "new.txt"]


def test_what_the_user_staged_stays_out_and_staged(repo):
    root, commands = repo
    write(root, a_txt="2\n", b_txt="mine\n")
    git(root, "add", "b.txt")
    shown, go = _asked(commands, message="change", paths=["a.txt"])
    assert shown["stays staged, not in this commit"] == "1 file" and "mine" not in shown["diff"]
    assert go()[0] and _last(root) == ["change", "a.txt"]
    assert git(root, "diff", "--cached", "--name-only").split() == ["b.txt"]


def test_without_paths_what_is_staged(repo):
    root, commands = repo
    write(root, a_txt="2\n", b_txt="2\n")
    with pytest.raises(ValueError, match="nothing is staged"):
        _asked(commands, message="change")
    git(root, "add", "a.txt")
    shown, go = _asked(commands, message="change")
    assert shown["files"] == "M a.txt"
    assert go()[0] and _last(root) == ["change", "a.txt"]


def test_what_is_staged_elsewhere_in_the_repository_is_named_too(repo):
    root, _commands = repo
    (root / "sub").mkdir()
    (root / "sub" / "x.txt").write_text("x\n")
    git(root, "add", "sub")
    write(root, a_txt="2\n")
    git(root, "add", "a.txt")
    core = open_workspace(root / "sub")
    try:
        shown, _go = _asked(core.commands, message="change")
    finally:
        core.close()
    assert "a.txt (outside of this folder)" in shown["files"] and "+2" in shown["diff"]


def test_a_folder_a_deleted_file_and_a_renamed_one(repo):
    root, commands = repo
    (root / "src").mkdir()
    (root / "src" / "x*.txt").write_text("x\n")
    (root / "b.txt").unlink()
    git(root, "mv", "c.txt", "d.txt")
    _shown, go = _asked(commands, message="change", paths=["src/", "b.txt", "d.txt"])
    assert go()[0] and git(root, "status", "--porcelain") == ""


def test_files_that_changed_while_the_user_read_are_not_committed(repo):
    root, commands = repo
    write(root, a_txt="2\n")
    _shown, go = _asked(commands, message="change", paths=["a.txt"])
    write(root, a_txt="3\n")
    done, said = go()
    assert not done and "changed while" in said and _last(root)[0] == "first"


def test_what_has_no_change_is_said_without_a_question(repo):
    _root, commands = repo
    with pytest.raises(ValueError, match="nothing changed in a.txt"):
        _asked(commands, message="change", paths=["a.txt"])


def test_a_refused_commit_leaves_new_files_as_they_were(repo):
    root, commands = repo
    hook = root / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho no; exit 1\n")
    hook.chmod(0o755)
    write(root, new_txt="new\n")
    _shown, go = _asked(commands, message="change", paths=["new.txt"])
    done, said = go()
    assert not done and "no" in said and git(root, "status", "--porcelain") == "?? new.txt\n"
