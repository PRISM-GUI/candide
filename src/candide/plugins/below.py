"""Projects in the folders below the opened one, where that one has none: a page in `web`, a server in `api`."""

from __future__ import annotations

import os
import pathlib
import shlex
from collections.abc import Callable, Iterator

from candide.core.trust import Trust
from candide.core.workspace import is_vendored

_DEEPEST = 2  # simplify: a package further down counts only when a file of the project names it, as a workspace does
_NO_PROJECTS = {"test", "tests", "testdata", "fixtures", "__fixtures__", "example", "examples", "playground", "playgrounds", "template", "templates", "dist", "build", "target"}


def may_have_one(folder: str) -> bool:
    """`folder`: from the opened one."""
    parts = folder.lower().split("/")
    return len(parts) <= _DEEPEST and _NO_PROJECTS.isdisjoint(parts) and not is_vendored(f"{folder}/") and not any(part.startswith(".") for part in parts)


def folders_with(file: str, root: pathlib.Path) -> list[str]:
    """Those below `root`, links not followed; none that the trust in `root` does not cover."""
    apart = Trust().needs_its_own(root)
    return sorted(folder for folder in _folders(root, "") if not apart(folder) and (root / folder / file).is_file() and not (root / folder / file).is_symlink())


def typed_in(folder: str, command_of: Callable[[str], str], id: str) -> str:
    """What a user would type to run a test of the project in `folder`, "" for one of the opened folder's own."""
    return f"cd {shlex.quote(folder)} && {command_of(id[len(folder) + 1 :])}" if folder else ""


def _folders(root: pathlib.Path, inside: str) -> Iterator[str]:
    try:
        with os.scandir(root / inside) as entries:
            names = [entry.name for entry in entries if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return
    for folder in (f"{inside}/{name}" if inside else name for name in names):
        if may_have_one(folder):
            yield folder
            yield from _folders(root, folder)
