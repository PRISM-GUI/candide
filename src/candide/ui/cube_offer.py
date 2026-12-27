"""The offer to write the CMake files of a project of STM32CubeIDE, and Build > Write CMake Files for STM32CubeIDE… Logic thread. Held by
the window, `w`."""

from __future__ import annotations

import functools
import pathlib

from candide.ui.offers import Offer

KEY = "cube"
_OFFER = "Made with STM32CubeIDE, which alone can build it so far. Candide can write the CMake files that do"
_BUTTON = "Write them"


class CubeOffer:
    def __init__(self, window):
        self.w = window
        self._folders: list[str] = []
        self._writing = self._failed = False

    @property
    def there(self) -> bool:
        return bool(self._folders)

    def files_changed(self) -> None:
        self._folders = [] if self.w.core.cube is None else self.w.core.cube.projects()
        if self._folders and self.w._meson.system is None and not self._writing and not self._failed:
            self.w._offers.make(Offer(KEY, _OFFER, _BUTTON if len(self._folders) == 1 else f"{_BUTTON}\u2026", self.choose, first=True))
        else:
            self.w._offers.withdraw(KEY)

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
        self.w._run_command("cube.write_cmake", worker=self.w._installer, folder=folder).add_done_callback(
            lambda done: self.w._post(lambda: self._written(folder, done))
        )

    def _written(self, folder: str, done) -> None:
        self._writing = False
        if done.cancelled() or done.exception() is not None:
            self._failed = True  # the status bar says why, and the menu still has it
            self.w._offers.withdraw(KEY)
            return
        self.w._offers.withdraw(KEY)
        self.w._open(str(pathlib.PurePosixPath(folder, "CMakeLists.txt")))  # its first lines say what is left out
        if not self.w.reopen():  # what builds a project is found when it opens
            self.w.offer_reopen("The CMake files are written: this folder is built with them once it opens again.")
