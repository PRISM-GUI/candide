"""The offer to open one of the projects of a folder that is none itself: a collection of examples, or a firmware beside other things. Those
of PlatformIO, and the folders of sources with a Makefile: each is built from its own folder. Logic thread. Held by the window, `w`."""

from __future__ import annotations

import pathlib

from candide.core.workspace import is_vendored
from candide.ui.offers import Offer

KEY = "folder"
_PLATFORMIO, _MAKE = "a PlatformIO project", "built with make"
_FILES = {"platformio.ini": _PLATFORMIO, "Makefile": _MAKE, "makefile": _MAKE, "GNUmakefile": _MAKE}
_ASIDE = {"doc", "docs", "test", "tests", "testing", "bench", "benchmarks", "regress", "script", "scripts", "website", "tools", "build", "debug", "release"}
_SOURCES = (".c", ".cc", ".cpp", ".cxx", ".s", ".S", ".v", ".sv", ".vhd", ".vhdl", ".f90", ".tex")
_OF_PYTHON = ("pyproject.toml", "setup.py", "setup.cfg")


def projects_below(files: list[str]) -> dict[str, str]:
    """The folder of each and what it is, from all the `files` of a folder that nothing builds. A Makefile counts beside the sources it
    builds, and not in what a project has for its documentation or its tests."""
    own = [pathlib.PurePosixPath(path) for path in files if not is_vendored(path)]
    if any(str(path) in _OF_PYTHON for path in own):
        return {}
    kinds = {str(path.parent): _FILES[path.name] for path in own if path.name in _FILES and path.parent.name}
    platformio = {folder: kind for folder, kind in kinds.items() if kind == _PLATFORMIO}
    with_sources = {str(path.parent) for path in own if path.suffix in _SOURCES}
    made = {folder: kind for folder, kind in kinds.items() if folder in with_sources and _ASIDE.isdisjoint(folder.lower().split("/"))}
    return dict(sorted((platformio or made).items()))


class FolderOffer:
    def __init__(self, window):
        self.w = window
        self._folders: list[str] = []

    def files_changed(self) -> None:
        w = self.w
        found = projects_below(w.core.workspace.files()) if w._meson.system is None else {}
        self._folders = list(found)
        if not found:
            w._offers.withdraw(KEY)
        elif len(found) == 1:
            [(only, kind)] = found.items()
            text = f"{only} is {kind}, from its own folder." if kind == _MAKE else f"{only} is {kind}, built from its own folder."
            w._offers.make(Offer(KEY, text, f"Open {only} in its own window", self._open(only)))
        else:
            many = f"{len(found)} PlatformIO projects, each" if _PLATFORMIO in found.values() else f"{len(found)} folders with a Makefile, each"
            w._offers.make(Offer(KEY, f"This folder has {many} built from its own folder: which one do you open?", "Choose\u2026", self.choose))

    def choose(self) -> None:
        self.w._quick.choose([(folder, self._open(folder)) for folder in self._folders], "Open which project, in a window of its own?")

    def _open(self, folder: str):
        return lambda: self.w._new_project.launch(self.w.core.workspace.root / folder)
