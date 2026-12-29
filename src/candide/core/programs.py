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
        return _as_on_disk(found) if found and not _is_in(found, projects) else None
    places = os.environ.get("PATH", os.defpath).split(os.pathsep) if folders is None else folders
    found = (shutil.which(os.path.join(place, name)) for place in places if os.path.isabs(place) and not _is_in(place, projects))
    program = next((one for one in found if one and not _is_in(one, projects)), None)
    return _as_on_disk(program) if program else None


def _as_on_disk(program: str) -> str:
    """Its name as the file has it: shutil.which builds it with the case of PATHEXT on Windows, `g++.EXE` for `g++.exe`,
    which no file there is called, and which a check of the name does not read as that compiler."""
    if os.name != "nt":
        return program
    folder, name = os.path.split(program)
    try:
        listed = os.listdir(folder)
    except OSError:  # a folder that is not there any more
        return program
    return os.path.join(folder, next((one for one in listed if one.lower() == name.lower()), name))


def _is_in(path: str, projects: list[pathlib.Path]) -> bool:
    real = pathlib.Path(path).resolve()
    return any(real.is_relative_to(project) for project in projects)
