"""The projects of STM32CubeIDE, which have no build file of their own: Candide writes the CMake files that build them, once and when it is
asked to."""

from __future__ import annotations

import itertools
import pathlib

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
        there = [
            name for name in files if (self._root / folder / name).exists() or not is_own_file(self._root, str(pathlib.PurePosixPath(folder, name)))
        ]
        if there:
            raise CubeError(f"{there[0]} is there already: nothing is written")
        self._write({self._root / folder / name: text for name, text in files.items()})
        left = f". Its first lines name what to check: {len(project.unread)}" if project.unread else ""
        return f"{' and '.join(files)} are written{'' if folder == '.' else f' in {folder}'}{left}"

    def _write(self, files: dict[pathlib.Path, str]) -> None:
        """All of them or none: one alone would keep the others from being written later."""
        try:
            for path, text in files.items():
                path.parent.mkdir(exist_ok=True)
                write_atomic(path, text)
        except OSError as error:
            for path in files:
                path.unlink(missing_ok=True)
            raise CubeError(f"Nothing is written: {error}") from None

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


def activate(core: Core) -> None:
    core.cube = CubeProjects(core)
