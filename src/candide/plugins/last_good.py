"""Which of the project's files changed since a command last worked, or a test last passed: kept in the project's
`.candide` folder."""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from candide.core.files import read_json, write_atomic
from candide.core.workspace import names_a_project_file
from candide.plugins.git import Git

_LARGEST_READ = 2_000_000  # bytes; a larger file is told apart by its size and date
_MAX_BYTES = 4_000_000
_KEPT = 20_000
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

Key = tuple[str, str]  # (where it ran, the command)


@dataclass(frozen=True)
class Snapshot:
    commit: str
    files: dict[str, str] = field(default_factory=dict)  # those not as in the commit -> what is in them


class LastGood:
    def __init__(self, folder: pathlib.Path | None):
        """`folder`: None keeps nothing on disk."""
        self._file = folder / "last_good.json" if folder is not None else None
        stored = read_json(self._file, _MAX_BYTES, allow_symlink=False) if self._file else None
        self._good: dict[Key, Snapshot] = _checked(stored)

    def get(self, key: Key) -> Snapshot | None:
        return self._good.get(key)

    def keep(self, keys: Iterable[Key], files: Snapshot) -> None:
        keys = dict.fromkeys(keys, files)
        others = {key: kept for key, kept in self._good.items() if key not in keys}
        self._good = dict(list({**others, **keys}.items())[-_KEPT:])

    def save(self) -> None:
        """Any thread, one at a time."""
        good = self._good  # replaced by `keep`, never changed
        snapshots = list({id(each): each for each in good.values()}.values())
        at = {id(each): index for index, each in enumerate(snapshots)}
        text = json.dumps({
            "snapshots": [[each.commit, each.files] for each in snapshots],
            "good": [[*key, at[id(each)]] for key, each in good.items()],
        })
        if self._file is not None and len(text) < _MAX_BYTES:
            write_atomic(self._file, text)


def _checked(stored: object) -> dict[Key, Snapshot]:
    """A cloned project could ship its own: a commit goes to git's command line, and paths are read."""
    try:
        snapshots = [Snapshot(commit, files) for commit, files in stored["snapshots"]]
        good = {(where, command): snapshots[at] for where, command, at in stored["good"]}
    except (TypeError, ValueError, KeyError, IndexError):
        return {}
    return {key: each for key, each in good.items() if all(isinstance(part, str) for part in key) and _is_sound(each)}


def _is_sound(each: Snapshot) -> bool:
    return (
        isinstance(each.commit, str) and _COMMIT.fullmatch(each.commit) is not None and isinstance(each.files, dict)
        and all(names_a_project_file(path) and isinstance(content, str) for path, content in each.files.items())
    )


def snapshot(git: Git) -> Snapshot | None:
    """The project's files as they are now; None before the first commit."""
    code, commit, _ = git._run(["git", "rev-parse", "--verify", "-q", "HEAD"])
    if code != 0:
        return None
    files = [*_names(git, "HEAD"), *git.untracked()]
    return Snapshot(commit.strip(), {path: _content(git.root / path) for path in files})


def changed_since(git: Git, then: Snapshot) -> list[str]:
    """LookupError when git no longer has the commit."""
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
    if code != 0:
        raise LookupError(f"git cannot compare {' and '.join(revisions)}")
    return [path for path in out.split("\0") if path]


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
