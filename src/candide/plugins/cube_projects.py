"""The projects of STM32CubeIDE, which have no build file of their own: Candide writes the CMake files that build them, once and when it is
asked to."""

from __future__ import annotations

import itertools
import os
import pathlib
from collections.abc import Mapping

from candide.core.core import Core
from candide.core.files import is_own_file, read_regular, write_atomic
from candide.core.workspace import is_vendored, names_a_project_file
from candide.plugins.cube_cmake import cmake_files
from candide.plugins.cube_ide import OPTIONS, CubeError, CubeProject, read_cube_project

SETTINGS, NAMED = ".cproject", ".project"
_LISTS = "CMakeLists.txt"
_DEEPEST = 2  # as a CMake project below the top is looked for: core/build_sources.py
_MOST = 40
_MOST_BYTES = 8 << 20


class CubeProjects:
    """Held by the core, `core`: its cube commands."""

    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._known: dict[str, tuple[int, bool]] = {}  # of each .cproject, its time when it was read, and whether it is STM32CubeIDE's
        core.commands.command("cube.projects")(self.projects)
        core.commands.command("cube.write_cmake", mutating=True)(self.write_cmake)

    def projects(self) -> list[str]:
        """The folders of the project ("." for its own) that STM32CubeIDE builds and CMake does not yet."""
        near = [
            path.removesuffix(SETTINGS).rstrip("/") or "."
            for path in self._core.workspace.files()
            if f"/{path}".endswith(f"/{SETTINGS}") and path.count("/") <= _DEEPEST and not is_vendored(path)
        ]
        nearest = sorted(near, key=lambda each: (each != ".", each.count("/"), each))
        lacking = (each for each in nearest if not (self._root / each / _LISTS).exists())
        return list(itertools.islice((each for each in lacking if self._is_cube_ide(f"{each}/{SETTINGS}")), _MOST))

    def write_cmake(self, folder: str = ".") -> str:
        """Write the CMake files that build a project of STM32CubeIDE (cube.projects lists them) as it does: its CMakeLists.txt, and one that
        names the compiler. Never over a file that is there. The answer says what of the project they leave out."""
        if folder not in self.projects():
            raise CubeError(f"{folder} is no project of STM32CubeIDE that lacks a {_LISTS}")
        project = self._read(folder)
        files = cmake_files(project)
        there = files_there(self._root, folder, files)
        if there:
            raise CubeError(f"{there[0]} is there already: nothing is written")
        try:
            write_all(self._root, folder, files)
        except OSError as error:
            raise CubeError(f"Nothing is written: {error}") from None
        return written(files, folder, len(project.unread))

    def _read(self, folder: str) -> CubeProject:
        def is_there(path: str) -> bool:
            return (
                names_a_project_file(path)
                and is_own_file(self._root, str(pathlib.PurePosixPath(folder, path)))
                and (self._root / folder / path).exists()
            )

        settings, named = (self._text(str(pathlib.PurePosixPath(folder, name))) for name in (SETTINGS, NAMED))
        return read_cube_project(settings, named, is_there)

    def _text(self, path: str) -> str:
        try:
            return read_regular(self._root / path, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
        except OSError as error:
            raise CubeError(f"{path} is not read: {error.strerror or error}") from None

    def _is_cube_ide(self, path: str) -> bool:
        try:
            when = (self._root / path).stat().st_mtime_ns
            if self._known.get(path, (0, False))[0] != when:
                self._known[path] = when, OPTIONS in self._text(path)
        except (OSError, CubeError):
            return False
        return self._known[path][1]


def files_there(root: pathlib.Path, folder: str, files: Mapping[str, str]) -> list[str]:
    """Those of the files that are there already, or that a link would lead out of the project."""
    return [name for name in files if (root / folder / name).exists() or not is_own_file(root, str(pathlib.PurePosixPath(folder, name)))]


def write_all(root: pathlib.Path, folder: str, files: Mapping[str, str]) -> None:
    """All of them or none: one alone would keep the others from being written later. OSError says what could not be written."""
    made: list[pathlib.Path] = []
    try:
        for name, text in files.items():
            path = root / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _claim(path)
            made.append(path)
            write_atomic(path, text)
    except OSError:
        for path in made:
            path.unlink(missing_ok=True)
        raise


def _claim(path: pathlib.Path) -> None:
    """Makes the file, empty, so that writing over it can only be over this call's own: one that came meanwhile is kept,
    and OSError says it is there."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))


def written(files: Mapping[str, str], folder: str, notes: int) -> str:
    """What write_cmake answers: the files, where they are, and how many things their first lines say to check."""
    names = list(files)
    said = f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0]
    left = f". Its first lines name what to check: {notes}" if notes else ""
    return f"{said} are written{'' if folder == '.' else f' in {folder}'}{left}"


def activate(core: Core) -> None:
    core.cube = CubeProjects(core)
