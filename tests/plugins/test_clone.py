"""Cloning into a new folder, from real local repositories: git's own address rewriting stands in
for the network."""

import os
import pathlib
import subprocess
import threading
import time

import pytest

from conftest import write_program

from candide.core.trust import Trust
from candide.plugins import clone as clone_module
from candide.plugins.clone import Clone, CloneError, clone_command, folder_name, is_address


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def no_gh(monkeypatch):
    which = clone_module.shutil.which
    monkeypatch.setattr(clone_module.shutil, "which", lambda name: None if name == "gh" else which(name))


@pytest.fixture
def remote(tmp_path, monkeypatch, no_gh):
    """https://github.com/alice/tool.git, really a folder here."""
    source = tmp_path / "source"
    source.mkdir()
    _git(source, "init", "-b", "main")
    _git(source, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "--allow-empty", "-m", "first")
    config = tmp_path / "gitconfig"
    config.write_text(f'[url "{source.as_posix()}"]\n\tinsteadOf = https://github.com/alice/tool.git\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))


def test_addresses():
    for good in ("alice/tool", "https://example.org/a/b.git", "git@github.com:a/b.git", "gh:a/b"):
        assert is_address(good)
    for bad in ("", "tool", "--upload-pack=x", "ext::sh -c x", "a b/c", "/etc", "-x/y"):
        assert not is_address(bad)


def test_the_folder_is_named_as_git_does():
    assert folder_name("alice/tool") == "tool"
    assert folder_name("alice/.github") == ".github"
    assert folder_name("git@github.com:a/b.git") == "b"
    for bad in ("https://example.org/..", "https://example.org/-x", "a/..", "a/.git", "https://h/x/.git.git", "https://h/.GIT", "https://h/x/.git."):
        with pytest.raises(CloneError):
            folder_name(bad)


def test_github_goes_through_gh_and_others_through_git(monkeypatch):
    monkeypatch.setattr(clone_module.shutil, "which", lambda name: f"/bin/{name}")
    into = pathlib.Path("x")
    assert clone_command("alice/tool", into)[:4] == ["gh", "repo", "clone", "alice/tool"]
    assert clone_command("git@github.com:alice/tool.git", into)[:4] == ["gh", "repo", "clone", "alice/tool"]
    assert clone_command("https://example.org/a/b", into)[:3] == ["git", "clone", "--"]


def test_an_address_that_ends_in_git_does_not_get_another_one(monkeypatch):
    into = pathlib.Path("x")
    monkeypatch.setattr(clone_module.shutil, "which", lambda name: f"/bin/{name}")
    assert clone_command("alice/tool.git", into) == ["gh", "repo", "clone", "alice/tool", "x"]
    monkeypatch.setattr(clone_module.shutil, "which", lambda name: None)
    assert clone_command("alice/tool.git", into) == ["git", "clone", "--", "https://github.com/alice/tool.git", "x"]


def test_a_repository_is_cloned(remote, tmp_path):
    folder = Clone("alice/tool", tmp_path).run()
    assert folder == tmp_path / "tool" and (folder / ".git").is_dir()


def test_a_clone_inside_a_trusted_folder_is_not_trusted(remote, tmp_path):
    Trust().trust(tmp_path)
    folder = Clone("alice/tool", tmp_path).run()
    assert not Trust().trusts(folder) and Trust().trusts(tmp_path / "other")


def test_a_folder_that_is_there_is_left_alone(remote, tmp_path):
    (tmp_path / "tool").mkdir()
    (tmp_path / "tool" / "mine.txt").write_text("keep")
    with pytest.raises(CloneError, match="already there"):
        Clone("alice/tool", tmp_path).run()
    assert (tmp_path / "tool" / "mine.txt").read_text() == "keep"


def test_a_failed_clone_says_why_and_leaves_nothing(no_gh, tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text(f'[url "{(tmp_path / "none").as_posix()}"]\n\tinsteadOf = https://example.org/a/b\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    with pytest.raises(CloneError) as error:
        Clone("https://example.org/a/b", tmp_path).run()
    assert str(error.value) and not (tmp_path / "b").exists()


def test_cancel_ends_the_clone_and_removes_what_it_made(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_program(
        bin_dir, "gh", "import os, sys, time\nos.makedirs(sys.argv[-1])\ntime.sleep(60)\n"
    )
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    clone = Clone("alice/tool", tmp_path)
    failed = []

    def run():
        try:
            clone.run()
        except CloneError as error:
            failed.append(str(error))

    thread = threading.Thread(target=run)
    thread.start()
    end = time.monotonic() + 10
    while not clone.folder.exists() and time.monotonic() < end:
        time.sleep(0.02)
    clone.cancel()
    thread.join(10)
    assert failed == ["Cancelled"] and not clone.folder.exists()
