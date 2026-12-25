"""Git in a folder whose files come from another machine: the mirror of an agent's worktree there. The user's configuration
may name programs by a relative path (core.hooksPath = .githooks, a filter's ./tools/clean), which would be files of that
folder: git runs no hook, no filter and no merge driver there. It is told by its environment, which reaches the git that `gh` starts too."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

_FILTERS, _DRIVERS = r"^filter\.", r"^merge\..*\.driver$"
_MERGE = "git merge-file --marker-size=%L %A %O %B"  # git's own; an empty driver would take our side and say nothing
_MOST_SHOWN = 5
_SECONDS = 10.0
_WORKTREES = (".candide", "worktrees")


def mark(worktree: Path) -> None:
    _mark_of(worktree).touch()


def unmark(worktree: Path) -> None:
    _mark_of(worktree).unlink(missing_ok=True)


def is_marked(folder: Path) -> bool:
    """`folder` is a marked worktree, or is inside one."""
    folder = Path(folder).resolve()
    return any(path.parts[-3:-1] == _WORKTREES and _mark_of(path).exists() for path in (folder, *folder.parents))


def guarded(environment: dict[str, str], folder: Path, repository: Path) -> dict[str, str]:
    """`environment` for a git that works in `folder`; as it is when that is not marked. `repository`: where its
    configuration is read, as the folder may not be there yet."""
    return _without_programs(environment, repository) if is_marked(folder) else environment


def check(environment: dict[str, str], repository: Path) -> None:
    """RuntimeError when this git is too old to be told."""
    if _git(["config", "--get", "core.hooksPath"], _without_programs(environment, repository), repository).strip() != os.devnull:
        raise RuntimeError("an agent on another machine needs git 2.31 or newer on this one")


def note(environment: dict[str, str], folder: Path, files: Iterable[str]) -> str:
    """For the user: which of these files have a git filter, which did not run for them; "" for none."""
    names = {key.split(".", 1)[1].rpartition(".")[0] for key in _keys(environment, folder, _FILTERS)}
    if not names:
        return ""
    given = "".join(f"{file}\0" for file in files)
    told = _git(["check-attr", "-z", "--stdin", "filter"], _without_programs(environment, folder), folder, given).split("\0")
    found = [(file, name) for file, name in zip(told[::3], told[2::3]) if name in names]
    if not found:
        return ""
    shown = ", ".join(file for file, _name in found[:_MOST_SHOWN]) + (f" and {len(found) - _MOST_SHOWN} more" if len(found) > _MOST_SHOWN else "")
    return (
        f"Git's filters ({', '.join(sorted({name for _file, name in found}))}) do not run for the files of an agent on another machine. "
        f"These are as git stores them, for Git LFS only pointers: {shown}"
    )


def _mark_of(worktree: Path) -> Path:
    """Beside the worktree: nothing that is fetched into it can be its mark."""
    return worktree.with_name(f"{worktree.name}.elsewhere")


def _without_programs(environment: dict[str, str], repository: Path) -> dict[str, str]:
    off = {"core.hooksPath": os.devnull, "core.fsmonitor": "false"}
    off |= dict.fromkeys(_keys(environment, repository, _FILTERS), "")
    off |= dict.fromkeys(_keys(environment, repository, _DRIVERS), _MERGE)
    return _with(environment, off)


def _keys(environment: dict[str, str], folder: Path, pattern: str) -> set[str]:
    found = _git(["config", "--name-only", "-z", "--get-regexp", pattern], environment, folder)
    return {key for key in found.split("\0") if key.count(".") > 1}


def _git(arguments: list[str], environment: dict[str, str], folder: Path, given: str = "") -> str:
    return subprocess.run(
        ["git", *arguments], cwd=folder, env=environment, input=given, capture_output=True, timeout=_SECONDS,
        text=True, encoding="utf-8", errors="surrogateescape",
    ).stdout


def _with(environment: dict[str, str], settings: dict[str, str]) -> dict[str, str]:
    start = int(environment.get("GIT_CONFIG_COUNT") or 0)
    added = {"GIT_CONFIG_COUNT": str(start + len(settings))}
    for number, (key, value) in enumerate(settings.items(), start):
        added |= {f"GIT_CONFIG_KEY_{number}": key, f"GIT_CONFIG_VALUE_{number}": value}
    return {**environment, **added}
