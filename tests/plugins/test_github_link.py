import subprocess

import pytest

from candide.plugins.git import Git
from candide.plugins.github import GitHub


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "r"
    (root / "sub").mkdir(parents=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "a@example.org")
    _git(root, "config", "user.name", "a")
    _git(root, "remote", "add", "origin", "git@github.com:alice/tool.git")
    (root / "sub" / "a b.py").write_text("one\ntwo\nthree\nfour\n")
    (root / "sub" / "p.md").write_text("one\n")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "first")
    return root


def _pushed(root, remote="origin"):
    """As if HEAD had been pushed there."""
    _git(root, "update-ref", f"refs/remotes/{remote}/main", "HEAD")
    return _git(root, "rev-parse", "HEAD")


def _link(root, path, lines=None, text=None):
    return GitHub(root).lines_link(Git(root), path, text if text is not None else (root / path).read_text(), lines)


def test_the_lines_are_those_of_the_last_commit_github_has(repository):
    first = _pushed(repository)
    here = f"https://github.com/alice/tool/blob/{first}/sub/a%20b.py"
    assert _link(repository, "sub/a b.py") == here
    assert _link(repository, "sub/a b.py", (2, 2)) == f"{here}#L2"
    (repository / "sub" / "a b.py").write_text("zero\none\ntwo\nthree\nfour\n")
    _git(repository, "commit", "-am", "not pushed")
    assert _link(repository, "sub/a b.py", (3, 4)) == f"{here}#L2-L3"
    assert _link(repository, "sub/a b.py", (4, 6), "zero\none\nnew\ntwo\nthree\nnew\n") == f"{here}#L2-L3"  # and what is not saved
    assert _link(repository / "sub", "a b.py", (3, 3)) == f"{here}#L2"  # a folder of the repository
    assert _link(repository, "sub/p.md", (1, 1)).endswith("/sub/p.md?plain=1#L1")
    with pytest.raises(ValueError, match="these lines"):
        _link(repository, "sub/a b.py", (1, 1))
    second = _pushed(repository)
    assert _link(repository, "sub/a b.py", (1, 1)).endswith(f"{second}/sub/a%20b.py#L1")


def test_what_github_does_not_have(repository):
    with pytest.raises(ValueError, match="push it first"):
        _link(repository, "sub/a b.py", (1, 1))
    _pushed(repository)
    (repository / "new.py").write_text("x\n")
    with pytest.raises(ValueError, match="new.py"):
        _link(repository, "new.py", (1, 1))


def test_the_remote_the_branch_follows_comes_first(repository):
    _git(repository, "remote", "add", "fork", "https://github.com/bob/tool")
    _git(repository, "remote", "add", "lab", "https://git.example.org/lab/tool")
    for remote in ("origin", "fork", "lab"):
        _pushed(repository, remote)
    assert "/alice/tool/" in _link(repository, "sub/p.md")
    _git(repository, "branch", "-u", "fork/main")
    assert "/bob/tool/" in _link(repository, "sub/p.md")
    _git(repository, "branch", "-u", "lab/main")
    assert "/alice/tool/" in _link(repository, "sub/p.md")
