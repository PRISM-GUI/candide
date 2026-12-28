"""The projects of Keil µVision, which have no build file of their own: Candide writes the CMake files that build them, once and when it is
asked to."""

from __future__ import annotations

import os
import pathlib
import posixpath
from collections.abc import Collection

from candide.core.core import Core
from candide.core.files import is_own_file, read_regular
from candide.core.workspace import is_vendored, names_a_project_file
from candide.plugins.cube_projects import files_there, write_all, written
from candide.plugins.keil import KeilError, read_keil_project
from candide.plugins.keil_cmake import keil_files

_ENDINGS = (".uvprojx", ".uvproj")
_LISTS = "CMakeLists.txt"
_DEEPEST = 3  # the folders below the top a project of µVision is looked for
_MOST, _MOST_LOOKED_AT = 40, 400
_MOST_BYTES = 8 << 20


class ProjectFolders:
    """The folders of a project, each listed once for the time of one call: what the paths it names are found with, whatever the case they
    are written in, and never through a link that leads out of the project."""

    def __init__(self, root: pathlib.Path, own: str = ""):
        self._root, self._own = root, own
        self._listed: dict[str, tuple[list[str], list[str]]] = {}
        self._folded: dict[str, dict[str, str]] = {}  # each name of a folder, by itself and by its letters whatever their case

    def listing(self, folder: str) -> list[str]:
        """The names a folder of the project has, its files and its folders, as the disk writes them; none when it is not there."""
        return [name for names in self._names(folder) for name in names]

    def find(self, path: str) -> str | None:
        """The real path of a path of the project, from the folder `own` of its file, or None: it is not there, or it leads out of the
        project."""
        return self._walk(self._own, path)

    def there(self, path: str) -> bool:
        """Whether the project has this path, from its own folder."""
        return self._walk("", path) is not None

    def _walk(self, here: str, path: str) -> str | None:
        for part in path.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not here:
                    return None
                here = posixpath.dirname(here)
                continue
            found = self._named(here, part)
            if found is None:
                return None
            here = found
        return here

    def _named(self, folder: str, part: str) -> str | None:
        """The path of a name in a folder, as the disk writes it: the exact name first, then the one of another case."""
        if folder not in self._folded:
            names = self.listing(folder)
            self._folded[folder] = {**{one.casefold(): one for one in reversed(names)}, **{one: one for one in names}}
        folded = self._folded[folder]
        found = folded.get(part) or folded.get(part.casefold())
        return None if found is None else (f"{folder}/{found}" if folder else found)

    def _names(self, folder: str) -> tuple[list[str], list[str]]:
        if folder not in self._listed:
            self._listed[folder] = _scan(self._root, folder)
        return self._listed[folder]


def _scan(root: pathlib.Path, folder: str) -> tuple[list[str], list[str]]:
    """The files and the folders of one folder of the project, the links that lead out of it gone."""
    files, folders = [], []
    try:
        with os.scandir(root / folder if folder else root) as entries:
            for entry in entries:
                if _leads_out(root, folder, entry):
                    continue
                (folders if _is_folder(entry) else files).append(entry.name)
    except OSError:
        pass
    return sorted(files), sorted(folders)


def _leads_out(root: pathlib.Path, folder: str, entry: os.DirEntry) -> bool:
    """Whether an entry of a folder is a link to what is outside the project, which nobody follows."""
    return entry.is_symlink() and not (root / folder / entry.name).resolve().is_relative_to(root)


def _is_folder(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:  # a link that goes round
        return False


def _one_of_a_kind(paths: list[str]) -> list[str]:
    """Those of the paths that a folder has no .uvprojx of the same name for: a project written twice is one project."""
    found = set(paths)
    return [path for path in paths if path.endswith(".uvprojx") or f"{path}x" not in found]


def _lists_above(root: pathlib.Path, folder: str) -> bool:
    """Whether a CMakeLists.txt is in this folder of the project, or in one above it, up to its own."""
    while True:
        if (root / folder / _LISTS).exists():
            return True
        if not folder:
            return False
        folder = posixpath.dirname(folder)


def _top(here: str, paths: Collection[str]) -> str:
    """The nearest folder of the project that holds the folder `here` is in, and all of `paths`, which are files or folders of it."""
    top = here
    for path in paths:
        while top and path != top and not path.startswith(f"{top}/"):
            top = posixpath.dirname(top)
    return top


def _checking(lists: str) -> int:
    """How many things the first lines of the CMakeLists.txt say to check."""
    return sum(1 for line in lists.splitlines() if line.startswith("#   "))


class KeilProjects:
    """Held by the core, `core`: its keil commands."""

    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        core.commands.command("keil.projects")(self.projects)
        core.commands.command("keil.write_cmake", mutating=True)(self.write_cmake)

    def projects(self) -> list[str]:
        """The .uvprojx and .uvproj files of the projects that Keil µVision builds and CMake does not yet, nearest to the top first. Only
        the names are looked at: it reads no file."""
        found = sorted(
            (path for path in self._core.workspace.files() if path.endswith(_ENDINGS) and path.count("/") <= _DEEPEST and not is_vendored(path)),
            key=lambda path: (path.count("/"), path),
        )
        return [path for path in _one_of_a_kind(found)[:_MOST_LOOKED_AT] if not _lists_above(self._root, posixpath.dirname(path))][:_MOST]

    def write_cmake(self, project: str) -> str:
        """Write the files that build a project of Keil µVision (keil.projects lists them) with CMake: its CMakeLists.txt, the startup file
        and the linker script in the words of GCC, and what GCC needs beside them. Never over a file that is there. The answer says what
        their first lines leave to check."""
        if project not in self.projects():
            raise KeilError(f"{project} is no project of Keil µVision that lacks a {_LISTS}")
        folders = ProjectFolders(self._root, posixpath.dirname(project))
        text = self._text(project)
        if text is None:
            raise KeilError(f"{project} cannot be read, or is larger than {_MOST_BYTES >> 20} MB")
        read = read_keil_project(text, folders.find)
        top = _top(posixpath.dirname(project), (*read.sources, *read.includes)) or "."
        files = keil_files(read, self._text, folders.there, folders.listing, top, posixpath.basename(project))
        there = files_there(self._root, top, files)
        if there:
            raise KeilError(f"{there[0]} is there already: nothing is written")
        try:
            write_all(self._root, top, files)
        except OSError as error:
            raise KeilError(f"Nothing is written: {error}") from None
        return written(files, top, _checking(files["CMakeLists.txt"]))

    def _text(self, path: str) -> str | None:
        """The text of a file of the project, or None when it is not one that Candide reads."""
        if not names_a_project_file(path) or not is_own_file(self._root, path):
            return None
        try:
            return read_regular(self._root / path, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
        except OSError:
            return None


def activate(core: Core) -> None:
    core.keil = KeilProjects(core)
