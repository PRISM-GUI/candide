"""Which of the project's files changed since a command last worked: kept while Candide runs, not on disk."""

from __future__ import annotations

import hashlib
import pathlib
from dataclasses import dataclass, field

from candide.plugins.git import Git

_LARGEST_READ = 2_000_000  # bytes; a larger file is told apart by its size and date


@dataclass(frozen=True)
class Snapshot:
    commit: str
    files: dict[str, str] = field(default_factory=dict)  # those not as in the commit -> what is in them


def snapshot(git: Git) -> Snapshot | None:
    """The project's files as they are now; None before the first commit."""
    code, commit, _ = git._run(["git", "rev-parse", "--verify", "-q", "HEAD"])
    if code != 0:
        return None
    files = [*_names(git, "HEAD"), *git.untracked()]
    return Snapshot(commit.strip(), {path: _content(git.root / path) for path in files})


def changed_since(git: Git, then: Snapshot) -> list[str]:
    now = snapshot(git)
    if now is None:
        return []
    committed = _names(git, then.commit, now.commit) if then.commit != now.commit else []
    return sorted(
        path
        for path in {*then.files, *now.files, *committed}
        if path not in then.files or then.files[path] != _content(git.root / path)
    )


def _names(git: Git, *revisions: str) -> list[str]:
    code, out, _ = git._run(["git", "diff", "--name-only", "--no-renames", "--relative", "-z", *revisions, "--"])
    return [path for path in out.split("\0") if path] if code == 0 else []


def _content(file: pathlib.Path) -> str:
    try:
        if file.is_symlink():
            return f"link {file.readlink()}"
        size = file.stat().st_size
        if size > _LARGEST_READ:
            return f"{size} {file.stat().st_mtime_ns}"
        return hashlib.sha256(file.read_bytes()).hexdigest()
    except OSError:
        return ""  # deleted
