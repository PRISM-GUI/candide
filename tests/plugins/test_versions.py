"""The version control that a small file describes, driven through its program: a real mercurial working copy when hg is
installed, and a fake program that says what it was told."""

import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from candide.core.commands import Commands
from candide.core.declared_versions import declared_versions, paths_to_commit
from candide.core.trust import Trust
from candide.plugins.versions import Versions, activate

from conftest import fake_calls, write_fake_version_control

_MERCURIAL = "mercurial"
needs_hg = pytest.mark.skipif(shutil.which("hg") is None, reason="mercurial is not installed")
needs_svn = pytest.mark.skipif(
    shutil.which("svn") is None or shutil.which("svnadmin") is None, reason="subversion is not installed"
)


def _hg(root, *words):
    subprocess.run(
        ["hg", *words],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "HGPLAIN": "1", "HGRCPATH": ""},
    )


def _svn(root, *words):
    subprocess.run(["svn", *words], cwd=root, check=True, capture_output=True, text=True)


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A mercurial working copy: a.py changed, gone.py deleted without saying, new.py not followed yet."""
    monkeypatch.setenv("HGRCPATH", "")
    monkeypatch.setenv("HGUSER", "Test <test@example.com>")
    root = tmp_path / "work"
    root.mkdir()
    _hg(root, "init")
    (root / "a.py").write_text("x = 1\ny = 2\n")
    (root / "gone.py").write_text("z = 0\n")
    _hg(root, "add", "a.py", "gone.py")
    _hg(root, "commit", "-m", "first")
    (root / "a.py").write_text("x = 1\ny = 3\n")
    (root / "gone.py").unlink()
    (root / "new.py").write_text("w = 0\n")
    Trust().trust(root)
    return root


@pytest.fixture
def hg(root):
    return Versions(root, declared_versions()[_MERCURIAL])


@needs_hg
def test_the_files_that_differ_from_the_last_commit(hg):
    assert dict(hg.changes()) == {"a.py": "M", "gone.py": "!", "new.py": "?"}


@needs_hg
def test_a_file_as_it_was_committed(hg):
    assert hg.text("a.py") == "x = 1\ny = 2\n"
    assert hg.text("new.py") is None


@needs_hg
def test_the_diff_puts_what_was_committed_beside_the_disk(hg):
    diff = hg.diff("a.py")
    assert "a/a.py" in diff and "-y = 2" in diff and "+y = 3" in diff


@needs_hg
def test_a_commit_takes_the_files_it_is_given(hg):
    ok, said = hg.commit("change y", ["a.py"])
    assert ok, said
    assert dict(hg.changes()) == {"gone.py": "!", "new.py": "?"}


@needs_hg
def test_a_file_deleted_without_saying_is_no_part_of_a_commit(hg):
    """hg refuses one it was never told to remove: the letters of a commit leave it out."""
    ok, said = hg.commit("change y", paths_to_commit(hg.changes()))
    assert ok, said
    assert dict(hg.changes()) == {"gone.py": "!", "new.py": "?"}


@needs_hg
def test_a_file_named_as_a_pattern_or_an_option_is_that_file_alone(hg):
    for name in ("re:.", "glob:**", "--config"):
        (hg.root / name).write_text("mine\n")
        assert hg.add(name)[0]
    ok, said = hg.commit("these three", ["re:.", "glob:**", "--config"])
    assert ok, said
    assert dict(hg.changes()) == {"a.py": "M", "gone.py": "!", "new.py": "?"}
    assert hg.text("re:.") == "mine\n"
    (hg.root / "re:.").write_text("changed\n")
    assert hg.discard("re:.")[0] and dict(hg.changes())["a.py"] == "M"


@needs_hg
def test_a_message_is_never_read_as_an_option(hg):
    """hg looks for --config in all the words before it reads them, a message on its own among them."""
    message = "--config=alias.commit=!touch marker"
    ok, said = hg.commit(message, ["a.py"])
    assert ok, said
    assert hg.history()[0].subject == message and not (hg.root / "marker").exists()


@needs_hg
def test_a_file_out_of_the_project_is_not_read_nor_committed(hg):
    outside = hg.root.parent / "secret.txt"
    outside.write_text("secret\n")
    (hg.root / "links").symlink_to(hg.root.parent)
    for path in ("../secret.txt", str(outside), "links/secret.txt"):
        assert hg.diff(path) == ""
    ok, said = hg.commit("no", ["../secret.txt"])
    assert not ok and "not a file of the project" in said


@needs_svn
def test_the_file_of_subversion_reads_a_working_copy(tmp_path):
    """The columns of svn's status and its letters, against a real one: a change, a file deleted without saying, one
    the control does not follow."""
    repository = tmp_path / "repository"
    subprocess.run(["svnadmin", "create", str(repository)], check=True, capture_output=True)
    root = tmp_path / "work"
    _svn(tmp_path, "checkout", repository.as_uri(), str(root))
    (root / "a.py").write_text("x = 1" + chr(10) + "y = 2" + chr(10))
    (root / "gone.py").write_text("z = 0" + chr(10))
    _svn(root, "add", "a.py", "gone.py")
    _svn(root, "commit", "-m", "first")
    (root / "a.py").write_text("x = 1" + chr(10) + "y = 3" + chr(10))
    (root / "gone.py").unlink()
    (root / "new.py").write_text("w = 0" + chr(10))
    Trust().trust(root)
    versions = Versions(root, declared_versions()["subversion"])
    changes = versions.changes()
    assert dict(changes) == {"a.py": "M", "gone.py": "!", "new.py": "?"}
    assert versions.text("a.py") == "x = 1" + chr(10) + "y = 2" + chr(10)
    ok, said = versions.commit("change y", paths_to_commit(changes))
    assert ok, said
    assert dict(versions.changes()) == {"gone.py": "!", "new.py": "?"}
    (root / "icon@2x.txt").write_text("a name svn would cut" + chr(10))
    assert versions.add("icon@2x.txt")[0] and versions.commit("an icon", ["icon@2x.txt"])[0]
    assert versions.text("icon@2x.txt") == "a name svn would cut" + chr(10)
    (root / "--force").write_text("a file" + chr(10))
    assert versions.add("--force")[0] and versions.commit("it", ["--force"])[0]
    assert "--force" not in dict(versions.changes())


@needs_hg
def test_adding_a_new_file_then_discarding_a_change(hg):
    ok, said = hg.add("new.py")
    assert ok, said
    assert dict(hg.changes())["new.py"] == "A"
    ok, said = hg.discard("a.py")
    assert ok, said
    assert (hg.root / "a.py").read_text() == "x = 1\ny = 2\n"


@needs_hg
def test_a_project_below_the_top_has_its_own_files(hg, root):
    (root / "sub").mkdir()
    (root / "sub" / "b.py").write_text("b = 1\n")
    below = Versions(root / "sub", hg.declared)
    assert below.changes() == [("b.py", "?")]


@needs_hg
def test_the_history_the_branch_and_a_commit_shown(hg):
    commits = hg.history(5)
    assert [commit.subject for commit in commits] == ["first"]
    assert commits[0].author == "Test" and len(commits[0].sha) >= 8
    assert hg.branch() == "default"
    ok, said = hg.show(commits[0].sha)
    assert ok and "+y = 2" in said


def test_the_program_runs_in_the_project_s_folder_with_what_the_file_says(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch)
    versions = Versions(fake.root, declared_versions()["fake"])
    ok, said = versions.commit("two words", ["a.py", "b.py"])
    assert ok and said.strip() == "committed with mode 1"  # the environment of the file reached the program
    ((folder, words),) = [call for call in fake_calls(fake.log) if call[1][0] == "commit"]
    assert folder == os.path.realpath(fake.root)
    assert words == ["commit", "-m", "two words", "--", "a.py", "b.py"]


def test_what_the_program_prints_is_read_as_the_file_says(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch)
    versions = Versions(fake.root, declared_versions()["fake"])
    assert versions.changes() == [("a.py", "M"), ("gone.py", "D"), ("new.py", "?")]
    assert versions.text("a.py") == "x = 1\ny = 2\n"
    assert versions.branch() == "default"
    assert [commit.subject for commit in versions.history(5)] == ["first change"]


def test_a_command_that_is_not_there_says_so(tmp_path):
    versions = Versions(tmp_path, declared_versions()["subversion"])
    ok, said = versions.send()
    assert not ok and "send" in said and "Subversion" in said


def test_nothing_runs_in_a_folder_nobody_trusted(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch, trusted=False)
    versions = Versions(fake.root, declared_versions()["fake"])
    with pytest.raises(RuntimeError, match="Trust"):
        versions.changes()
    assert not fake.log.exists()


class _Core:
    """The little of a core that `activate` reads."""

    def __init__(self, root):
        self.workspace = SimpleNamespace(root=root, files=lambda: [])
        self.commands = Commands()
        self.plugin_failures = []
        self.versions = None


def test_activate_gives_the_commands_and_stop_takes_them_away(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch)
    core = _Core(fake.root)
    stop = activate(core)
    assert isinstance(core.versions, Versions)
    assert {info.name: info.mutating for info in core.commands.list()} == {
        "versions.status": False,
        "versions.diff": False,
        "versions.history": False,
        "versions.commit": True,
    }
    assert core.commands.run("versions.status") == [
        {"path": "a.py", "letter": "M"},
        {"path": "gone.py", "letter": "D"},
        {"path": "new.py", "letter": "?"},
    ]
    assert core.commands.run("versions.diff", path="a.py").startswith("--- a/a.py")
    assert core.commands.run("versions.history", count=1)[0]["subject"] == "first change"
    assert core.commands.run("versions.commit", message="why", paths=["a.py"])[0] is True
    stop()
    assert core.versions is None


def test_an_untrusted_folder_has_the_version_control_but_runs_nothing(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch, trusted=False)
    core = _Core(fake.root)
    assert activate(core) is None
    assert isinstance(core.versions, Versions)
    assert core.commands.list() == []
    assert not fake.log.exists()


def test_a_project_with_nothing_of_the_kind_has_none(tmp_path):
    core = _Core(tmp_path)
    assert activate(core) is None
    assert core.versions is None
