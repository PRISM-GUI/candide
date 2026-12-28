"""The offer to write the CMake files of a project of STM32CubeIDE, or of one of Keil µVision, and Build > Write CMake Files… Logic
thread. Held by the window, `w`."""

from __future__ import annotations

import functools
import pathlib

from candide.ui.offers import Offer

KEY = "cube"
_OFFER = "Made with STM32CubeIDE, which alone can build it so far. Candide can write the CMake files that do"
_KEIL = "Made with Keil µVision, which runs only on Windows. Candide can write the CMake files that build it with GCC"
_BUTTON = "Write them"
# The command that writes the files of each kind of project, and the name it takes its project by.
_COMMANDS = {"cube": ("cube.write_cmake", "folder"), "keil": ("keil.write_cmake", "project")}
_PROJECT_FILES = (".uvprojx", ".uvproj")


class CubeOffer:
    def __init__(self, window):
        self.w = window
        self._kind = "cube"  # whose files it writes: those of STM32CubeIDE, or those of Keil µVision
        self._folders: list[str] = []
        self._writing = self._failed = False

    @property
    def there(self) -> bool:
        return bool(self._folders)

    def files_changed(self) -> None:
        self._kind, self._folders = self._projects()
        if self._folders and self.w._meson.system is None and not self._writing and not self._failed:
            said = _OFFER if self._kind == "cube" else _KEIL
            self.w._offers.make(Offer(KEY, said, _BUTTON if len(self._folders) == 1 else f"{_BUTTON}\u2026", self.choose, first=True))
        else:
            self.w._offers.withdraw(KEY)

    def _projects(self) -> tuple[str, list[str]]:
        """Whose files would be written, and for which projects: those of STM32CubeIDE first, and those of Keil µVision when there is
        none of them."""
        cube = [] if self.w.core.cube is None else self.w.core.cube.projects()
        if cube or self.w.core.keil is None:
            return "cube", cube
        return "keil", self.w.core.keil.projects()

    def choose(self) -> None:
        """Of the only one; or the user says which."""
        if self._writing:
            return
        if len(self._folders) == 1:
            self._write(self._folders[0])
        elif self._folders:
            self.w._quick.choose(
                [(folder, functools.partial(self._write, folder)) for folder in self._folders], "Write the CMake files of which project?"
            )

    def _write(self, folder: str) -> None:
        self._writing = True
        command, keyword = _COMMANDS[self._kind]
        self.w._run_command(command, worker=self.w._installer, **{keyword: folder}).add_done_callback(
            lambda done: self.w._post(lambda: self._written(folder, done))
        )

    def _written(self, folder: str, done) -> None:
        self._writing = False
        if done.cancelled() or done.exception() is not None:
            self._failed = True  # the status bar says why, and the menu still has it
            self.w._offers.withdraw(KEY)
            return
        self.w._offers.withdraw(KEY)
        self.w._open(self._lists_of(folder))  # its first lines say what is left out
        if not self.w.reopen():  # what builds a project is found when it opens
            self.w.offer_reopen("The CMake files are written: this folder is built with them once it opens again.")

    def _lists_of(self, project: str) -> str:
        """The CMakeLists.txt that was written for the project at `project`: in its folder, or in one above it, where the project
        starts."""
        here = pathlib.PurePosixPath(project)
        if here.suffix in _PROJECT_FILES:
            here = here.parent
        while not (self.w.core.workspace.root / here / "CMakeLists.txt").is_file() and str(here) != ".":
            here = here.parent
        return str(here / "CMakeLists.txt")
