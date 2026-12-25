"""Git in a folder whose files come from another machine: the mirror of an agent's worktree there. The user's configuration
may name programs by a relative path (core.hooksPath = .githooks, a filter's ./tools/clean), which would be files of that
folder: git runs no hook and no filter there. It is told by its environment, which reaches the git that `gh` starts too."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

NO_HOOKS = ("-c", f"core.hooksPath={os.devnull}")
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
    if not is_marked(folder):
        return environment
    off = {"core.hooksPath": os.devnull, "core.fsmonitor": "false"}
    for name in _filters(environment, repository):
        off |= {f"{name}.clean": "", f"{name}.smudge": "", f"{name}.process": "", f"{name}.required": "false"}
    return _with(environment, off)


def _mark_of(worktree: Path) -> Path:
    """Beside the worktree: nothing that is fetched into it can be its mark."""
    return worktree.with_name(f"{worktree.name}.elsewhere")


def _filters(environment: dict[str, str], folder: Path) -> set[str]:
    """`filter.lfs` and the like."""
    found = subprocess.run(
        ["git", "config", "--name-only", "-z", "--get-regexp", r"^filter\."],
        cwd=folder, env=environment, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape", timeout=_SECONDS,
    )
    return {key.rpartition(".")[0] for key in found.stdout.split("\0") if key.count(".") > 1}


def _with(environment: dict[str, str], settings: dict[str, str]) -> dict[str, str]:
    start = int(environment.get("GIT_CONFIG_COUNT") or 0)
    added = {"GIT_CONFIG_COUNT": str(start + len(settings))}
    for number, (key, value) in enumerate(settings.items(), start):
        added |= {f"GIT_CONFIG_KEY_{number}": key, f"GIT_CONFIG_VALUE_{number}": value}
    return {**environment, **added}
