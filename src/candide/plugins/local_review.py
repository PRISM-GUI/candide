"""The user's own changes, read for the review tab as a pull request's are: what is not committed,
or what the branch has more than the main one."""

from __future__ import annotations

import hashlib
import pathlib

from candide.plugins.changed_files import changed_files, disk_text, whole
from candide.plugins.git import Git
from candide.plugins.pull_review import Pull

CHANGES, BRANCH = "changes", "branch"
MOST_FILES = 2000
# where a branch goes in the end: the project's own main one before a fork's, a remote's before the local
_MAIN = [f"{remote}/{name}" for remote in ("upstream", "origin") for name in ("HEAD", "main", "master")] + ["main", "master"]


class NoOtherBranch(RuntimeError):
    """This branch is the main one, and no remote has it."""


def read_local(root: pathlib.Path, what: str) -> Pull:
    """`what`: CHANGES or BRANCH. Its `head` is another one as soon as something changed."""
    git = Git(root)
    return _changes(git) if what == CHANGES else _branch(git)


def _changes(git: Git) -> Pull:
    base, new = git._base(), [path for path in git.untracked() if not path.endswith("/")]  # another repository
    if len(new) > MOST_FILES:
        raise RuntimeError(f"{len(new)} files are new, too many to review: does .gitignore miss a folder?")
    files = (*changed_files(git, base, here=True), *(whole(path, disk_text(git.root, path)) for path in new))
    files = tuple(sorted(files, key=lambda file: file.path))
    version = hashlib.sha256(repr((base, files)).encode("utf-8", "replace")).hexdigest()
    return Pull(str(git.root), 0, base, version, files, CHANGES, "Uncommitted changes", f"{git.root}#{CHANGES}")


def _branch(git: Git) -> Pull:
    head = _commit(git, "HEAD")
    if not head:
        raise RuntimeError("there is no commit yet")
    _, name, _ = git._run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    name = name.strip()
    name = head[:8] if name == "HEAD" else name
    main = next((each for each in _MAIN if each != name and _commit(git, each)), None)
    if main is None:
        raise NoOtherBranch("there is no other branch to compare with")
    code, base, _ = git._run(["git", "merge-base", main, head])
    if code != 0:
        raise RuntimeError(f"{name} and {main} have no commit in common")
    base = base.strip()
    files = changed_files(git, base, head, here=True)
    return Pull(str(git.root), 0, base, head, files, BRANCH, f"{name}, since {_full(git, main)}", f"{git.root}#{BRANCH} {name}")


def _commit(git: Git, name: str) -> str:
    code, out, _ = git._run(["git", "rev-parse", "--verify", "-q", "--end-of-options", f"{name}^{{commit}}"])
    return out.strip() if code == 0 else ""


def _full(git: Git, name: str) -> str:
    """origin/HEAD is told as the branch it stands for."""
    code, out, _ = git._run(["git", "rev-parse", "--abbrev-ref", name])
    return out.strip() if code == 0 and out.strip() else name
