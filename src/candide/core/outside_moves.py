"""Files that got another name, told from two looks at the disk."""

from __future__ import annotations

import pathlib
from collections.abc import Callable, Iterable, Mapping
from pathlib import PurePosixPath
from typing import NamedTuple


class Stamp(NamedTuple):
    """What a file keeps when it gets another name, and hardly shares with another file.
    simplify: one written again under its new name is a new file, and is not followed; its text would tell."""

    inode: int
    size: int
    modified: int


def stamps(root: pathlib.Path, paths: Iterable[str], known: Mapping[str, Stamp] = {}) -> dict[str, Stamp]:
    """Those in `known` are not looked at again."""
    found = {}
    for path in paths:
        stamp = known.get(path) or _stamp(root / path)
        if stamp is not None:
            found[path] = stamp
    return found


def _stamp(file: pathlib.Path) -> Stamp | None:
    try:
        status = file.lstat()
    except OSError:
        return None
    return Stamp(status.st_ino, status.st_size, status.st_mtime_ns)


def moves(before: Mapping[str, Stamp], after: Mapping[str, Stamp], is_there: Callable[[str], bool]) -> list[tuple[str, str]]:
    """(old name, new name) of each file that moved, or of the folder when all of it did. `is_there` says it of a
    folder now."""
    came = {after[path]: path for path in after.keys() - before.keys()}
    pairs = sorted((path, came[before[path]]) for path in before.keys() - after.keys() if before[path] in came)
    return list(dict.fromkeys(_of_folder(old, new, is_there) for old, new in pairs))


def _of_folder(old: str, new: str, is_there: Callable[[str], bool]) -> tuple[str, str]:
    """The highest folder that is gone and explains the pair, or the pair itself."""
    above, below = PurePosixPath(old), PurePosixPath(new)
    best = old, new
    while above.name == below.name and len(above.parts) > 1 and len(below.parts) > 1:
        above, below = above.parent, below.parent
        if is_there(above.as_posix()):
            break
        best = above.as_posix(), below.as_posix()
    return best
