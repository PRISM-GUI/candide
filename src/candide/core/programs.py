"""Finding a program by its name, never one that a project brought: its files are other people's."""

from __future__ import annotations

import os
import pathlib
import shutil
from collections.abc import Collection, Iterable


def find(name: str, folders: Iterable[str] | None = None, *, outside: Collection[pathlib.Path] = ()) -> str | None:
    """In the PATH's folders, or in `folders`. One named from where Candide runs (`.`, `node_modules/.bin`) is passed
    over, and so is one that is, or leads, in a folder of `outside`. Unlike shutil.which, the folder Candide runs in
    is not looked at first on Windows."""
    projects = [pathlib.Path(project).resolve() for project in outside]
    if os.path.isabs(name):
        found = shutil.which(name)
        return found if found and not _is_in(found, projects) else None
    places = os.environ.get("PATH", os.defpath).split(os.pathsep) if folders is None else folders
    found = (shutil.which(os.path.join(place, name)) for place in places if os.path.isabs(place) and not _is_in(place, projects))
    return next((program for program in found if program and not _is_in(program, projects)), None)


def _is_in(path: str, projects: list[pathlib.Path]) -> bool:
    real = pathlib.Path(path).resolve()
    return any(real.is_relative_to(project) for project in projects)
