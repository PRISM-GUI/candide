"""The commit an agent asks for, on real repositories."""

import contextvars
import os

import pytest

from candide.core.commands import CALLER
from candide.core.core import open_workspace
from candide.plugins.git import Git
from git_help import configured, git, made, write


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
    assert "M a.txt" in shown["files"] and "+2" in shown["diff"]


def test_a_folder_a_deleted_file_and_a_renamed_one(repo):
    root, commands = repo
    (root / "src").mkdir()
    (root / "src" / ("x[1].txt" if os.name == "nt" else "x*.txt")).write_text("x\n")  # a pattern for git, were it not told otherwise
    (root / "b.txt").unlink()
    git(root, "mv", "c.txt", "d.txt")
    _shown, go = _asked(commands, message="change", paths=["src/", "b.txt", "d.txt"])
    assert go()[0] and git(root, "status", "--porcelain") == ""


@pytest.mark.parametrize("paths", [["a.txt", "b.bin"], None])
def test_what_the_user_read_is_committed_to_the_byte(repo, paths):
    """The diff of a binary file says nothing of its bytes: the files may change while the user reads."""
    root, commands = repo
    write(root, a_txt="2\n")
    (root / "b.bin").write_bytes(b"\0one")
    if paths is None:
        git(root, "add", "-A")
    _shown, go = _asked(commands, message="change", paths=paths)
    write(root, a_txt="3\n")
    (root / "b.bin").write_bytes(b"\0two")
    if paths is None:
        git(root, "add", "-A")
    assert go()[0]
    assert git(root, "show", "HEAD:a.txt") == "2\n" and git(root, "show", "HEAD:b.bin") == "\0one"
    assert (root / "a.txt").read_text() == "3\n" and "a.txt" in git(root, "status", "--porcelain")


def test_two_questions_alike_commit_each_what_it_showed(repo):
    root, commands = repo
    first, second = contextvars.copy_context(), contextvars.copy_context()
    write(root, a_txt="2\n")
    _shown, go = first.run(_asked, commands, message="change", paths=["a.txt"])
    write(root, a_txt="3\n")
    _shown, go_on = second.run(_asked, commands, message="change", paths=["a.txt"])
    assert first.run(go)[0] and git(root, "show", "HEAD:a.txt") == "2\n"
    done, said = second.run(go_on)
    assert not done and "branch changed" in said


def test_an_agents_commit_nobody_was_asked_about_is_refused(repo):
    root, commands = repo
    write(root, a_txt="2\n")
    _shown, go = _asked(commands, message="change", paths=["a.txt"])
    done, said = commands.run("git.commit", message="another", paths=["a.txt"])
    assert not done and "not asked" in said
    assert not go()[0] and _last(root)[0] == "first"  # a question is good for one call


def test_when_git_cannot_say_what_changed_nothing_is_asked(repo, monkeypatch):
    root, commands = repo
    write(root, a_txt="2\n")
    run = Git._run_bytes
    monkeypatch.setattr(Git, "_run_bytes", lambda self, argv, *more, **how: (128, b"", b"fatal: broken") if argv[1] == "diff" else run(self, argv, *more, **how))
    with pytest.raises(RuntimeError, match="broken"):
        _asked(commands, message="change", paths=["a.txt"])
    monkeypatch.undo()
    assert not commands.run("git.commit", message="change", paths=["a.txt"])[0]


def _merging(root):
    git(root, "switch", "-c", "fix")
    write(root, a_txt="fix\n")
    git(root, "commit", "-am", "fix")
    git(root, "switch", "main")
    write(root, a_txt="main\n")
    git(root, "commit", "-am", "main")
    git(root, "merge", "fix", check=False)


def test_a_merge_is_concluded_with_all_that_is_staged(repo):
    root, commands = repo
    _merging(root)
    with pytest.raises(RuntimeError):  # in conflict still
        _asked(commands, message="merge")
    write(root, a_txt="both\n")
    git(root, "add", "a.txt")
    with pytest.raises(ValueError, match="under way"):
        _asked(commands, message="merge", paths=["a.txt"])
    _shown, go = _asked(commands, message="merge")
    assert go()[0] and len(git(root, "log", "-1", "--format=%P").split()) == 2 and git(root, "status", "--porcelain") == ""


_STAGING = [("git.stage", {"path": "a.txt"}), ("git.unstage", {"path": "a.txt"}), ("git.stage_all", {}), ("git.unstage_all", {}),
            ("git.stage_lines", {"path": "a.txt", "first": 1, "last": 1})]


@pytest.mark.parametrize("name, given", _STAGING)
def test_staging_asks_only_where_something_could_be_lost(repo, name, given):
    root, commands = repo
    info = next(each for each in commands.list() if each.name == name)
    write(root, a_txt="2\n")
    assert not info.needs_approval(given)
    git(root, "add", "a.txt")
    assert not info.needs_approval(given)  # the file has it too
    write(root, a_txt="3\n")
    assert info.needs_approval(given) and "a.txt" in info.shown(given)["asked because"]
    git(root, "reset", "-q", "--hard")
    _merging(root)
    assert info.needs_approval(given) and "under way" in info.shown(given)["asked because"]


def test_staging_all_asks_for_a_part_staged_outside_of_the_folder(tmp_path):
    """It goes beyond the folder that is open."""
    root = made(tmp_path / "work", a_txt="1\n")
    (root / "sub").mkdir()
    core = open_workspace(root / "sub")
    write(root, a_txt="2\n")
    git(root, "add", "a.txt")
    write(root, a_txt="3\n")
    asks = {each.name: each.needs_approval({}) for each in core.commands.list() if each.name in ("git.stage_all", "git.unstage_all")}
    core.close()
    assert asks == {"git.stage_all": True, "git.unstage_all": True}


@pytest.fixture
def hidden(repo, tmp_path):
    """A submodule that the repository itself says to tell nothing of, at a commit that is staged and not committed."""
    root, commands = repo
    library = made(tmp_path / "library", x_txt="1\n")
    git(root, "-c", "protocol.file.allow=always", "submodule", "add", str(library), "library")
    git(root, "config", "-f", ".gitmodules", "submodule.library.ignore", "all")
    git(root, "config", "diff.ignoreSubmodules", "all")
    git(root, "add", ".gitmodules")
    git(root, "commit", "-m", "library")
    _moved(root, "one")
    return root, commands


def _moved(root, message):
    configured(root / "library")
    git(root / "library", "commit", "--allow-empty", "-m", message)
    commit = git(root / "library", "rev-parse", "HEAD").strip()
    git(root, "update-index", "--cacheinfo", f"160000,{commit},library")
    return commit


def test_a_submodule_the_repository_hides_shows_in_the_question(hidden):
    root, commands = hidden
    shown, _go = _asked(commands, message="change")
    assert shown["files"] == "M library" and "+Subproject commit" in shown["diff"]
    write(root, a_txt="2\n")
    shown, _go = _asked(commands, message="change", paths=["a.txt"])
    assert shown["files"] == "M a.txt" and shown["stays staged, not in this commit"] == "1 file"


def test_a_change_git_does_not_list_is_not_asked_about(repo, monkeypatch):
    root, commands = repo
    write(root, a_txt="2\n")
    run = Git._run
    monkeypatch.setattr(Git, "_run", lambda self, argv, *more, **how: (0, "", "") if "--name-status" in argv else run(self, argv, *more, **how))
    with pytest.raises(RuntimeError, match="which files"):
        _asked(commands, message="change", paths=["a.txt"])


def test_unstaging_a_hidden_submodule_that_moved_on_asks(hidden):
    root, commands = hidden
    asks = next(each for each in commands.list() if each.name == "git.unstage_all").needs_approval
    assert not asks({})
    git(root / "library", "commit", "--allow-empty", "-m", "two")
    assert asks({})


@pytest.mark.parametrize("message", ["fix\u3164", f"fix{chr(0x3000) * 60}and more", "fix\n\n\n\n\nand more"])
def test_a_message_that_hides_something_is_not_asked_about(repo, message):
    root, commands = repo
    write(root, a_txt="2\n")
    with pytest.raises(ValueError):
        _asked(commands, message=message, paths=["a.txt"])


@pytest.mark.skipif(os.name == "nt", reason="no such names there")
@pytest.mark.parametrize("name, said", [("x\nA safe.txt", "x\\nA\\x20safe.txt"), ("x\u202etxt", "x\\u202etxt"), ("x\u3164", "x\\u3164"), ("x\u00a0y", "x\\xa0y")])
def test_a_files_name_shows_all_it_holds(repo, name, said):
    root, commands = repo
    (root / name).write_text("new\n")
    shown, go = _asked(commands, message="change", paths=[name])
    assert shown["files"] == f"A {said}"
    assert go()[0]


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
