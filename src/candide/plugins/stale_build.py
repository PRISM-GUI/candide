"""The files a build folder was made from that have changed since: until it is made again, the commands and the include
folders it gives for each file are the old ones, which editors read."""

import os
import pathlib
from collections.abc import Iterable


def changed_since(root: pathlib.Path, files: Iterable[str], made: pathlib.Path | None) -> list[str]:
    """Those of the project, by their path in it, that are newer than `made`, the last file that making the folder writes.
    None when there is no such file. The names come from the build folder: nothing out of the project is looked at."""
    then = _changed_at(made) if made is not None else None
    if then is None:
        return []
    inside = sorted({relative for file in files if (relative := _inside(root, file))})
    return [relative for relative in inside if (_changed_at(root / relative) or 0) > then]


def _inside(root: pathlib.Path, file: str) -> str:
    path = pathlib.PurePath(root, file)
    return path.relative_to(root).as_posix() if root in path.parents and ".." not in path.parts else ""


def _changed_at(path: pathlib.Path) -> int | None:
    try:
        return os.lstat(path).st_mtime_ns
    except (OSError, ValueError):
        return None
