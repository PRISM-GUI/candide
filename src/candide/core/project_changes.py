"""What a language server wants done to the project when files come, go or get another name with the edits."""

from __future__ import annotations

import os
import pathlib
import re
from collections.abc import Collection, Iterable

from candide.core.code_model import Change, FileChange, TextEdit
from candide.core.files import is_own_file
from candide.core.workspace import is_library, names_a_project_file

_NOT_OURS = {".git", "git~1", ".candide"}  # git~1: the short name Windows gives it
_INVISIBLE = re.compile("[\u200c-\u200f\u202a-\u202e\u206a-\u206f\ufeff]")  # a Mac's disk passes over them in a name
_MOST_LINES = 12


def touches_files(changes: Iterable[Change]) -> bool:
    return any(isinstance(change, FileChange) for change in changes)


def paths_of(change: Change) -> list[str]:
    return [change.path, change.new_path] if isinstance(change, FileChange) and change.what == "rename" else [change.path]


def refusal(root: pathlib.Path, changes: Iterable[Change], unsaved: Collection[str]) -> str:
    """Why none of `changes` is to be made, "" when all of them can."""
    files = _Files(root, unsaved)
    return next((said for change in changes if (said := files.refuses(change))), "")


def described(changes: list[Change]) -> str:
    """A line for each file that comes, goes or changes."""
    made = {change.path for change in changes if isinstance(change, FileChange) and change.what == "create"}
    edited = dict.fromkeys(change.path for change in changes if isinstance(change, TextEdit) and change.path not in made)
    lines = [_said(change) for change in changes if isinstance(change, FileChange)] + [f"Edit {path}" for path in edited]
    more = [f"... and {len(lines) - _MOST_LINES} more"] if len(lines) > _MOST_LINES else []
    return "\n".join([*lines[:_MOST_LINES], *more])


def is_ours(root: pathlib.Path, path: str) -> bool:
    """Whether `path` is a file of the project's own as the disk is now: not reached through a link, nor
    git's, Candide's or a library's."""
    return (
        names_a_project_file(path)
        and not _INVISIBLE.search(path)
        and not _NOT_OURS & set(map(_on_any_disk, pathlib.PurePosixPath(path).parts))
        and is_own_file(root, path)
        and not _is_in_a_folder_not_ours(root, path)
        and not is_library(root, path)
    )


def _is_in_a_folder_not_ours(root: pathlib.Path, path: str) -> bool:
    """Asked of the disk itself, whatever the names."""
    kept = [root / name for name in _NOT_OURS if os.path.lexists(root / name)]
    if not all(folder.exists() for folder in kept):
        return True  # a link to nothing yet: any folder made now could be it
    file = root / path
    folders = [folder for folder in (file, *file.parents) if folder.is_relative_to(root) and folder.exists()]
    return any(_is_gits(folder) or any(os.path.samefile(folder, other) for other in kept) for folder in folders)


def _is_gits(folder: pathlib.Path) -> bool:
    return all((folder / name).exists() for name in ("HEAD", "objects", "refs"))


def _on_any_disk(name: str) -> str:
    """The name a Mac's or a Windows disk goes by: no case, and there no end in dots or spaces, nor what follows a colon."""
    return name.partition(":")[0].rstrip(". ").lower()


def _said(change: FileChange) -> str:
    return f"{change.what.capitalize()} {' to '.join(paths_of(change))}"


class _Files:
    """Which files are there once the changes asked about so far are made."""

    def __init__(self, root: pathlib.Path, unsaved: Collection[str]):
        self._root, self._unsaved = root, unsaved
        self._now: dict[str, bool] = {}

    def refuses(self, change: Change) -> str:
        if other := next((path for path in paths_of(change) if not is_ours(self._root, path)), None):
            return f"it would change {other}, which is not the project's"
        if isinstance(change, TextEdit):
            return "" if self._is_there(change.path) else f"{change.path} is not there"
        return {"create": self._create, "rename": self._rename, "delete": self._delete}[change.what](change)

    def _is_there(self, path: str) -> bool:
        return self._now.get(path, (self._root / path).exists())

    def _create(self, change: FileChange) -> str:
        if self._is_there(change.path) and not change.lenient:
            return f"{change.path} already exists"
        self._now[change.path] = True
        return ""

    def _rename(self, change: FileChange) -> str:
        if not self._is_there(change.path):
            return f"{change.path} is not there"
        if self._is_there(change.new_path):
            return f"{change.new_path} already exists"
        self._now |= {change.path: False, change.new_path: True}
        return ""

    def _delete(self, change: FileChange) -> str:
        if not self._is_there(change.path):
            return "" if change.lenient else f"{change.path} is not there"
        if (self._root / change.path).is_dir():  # simplify: a folder's files would all have to be kept to be put back
            return f"it would delete the folder {change.path}"
        if change.path in self._unsaved:
            return f"{change.path} has unsaved edits"
        self._now[change.path] = False
        return ""
