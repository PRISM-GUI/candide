"""Run File on a QML page opens its window, with the viewer of the project's PySide6, of the Qt that is installed, or of the PySide6
Candide has for the language server."""

from __future__ import annotations

import pathlib

from candide.core import programs, tools
from candide.core.core import Core
from candide.core.files import is_own_file
from candide.core.trust import Trust
from candide.core.workspace import environment_python, names_a_project_file
from candide.plugins.run import Program, answer_of, environment_of

_LANGUAGE = "qml"
_PYSIDE = "pyside6-qml"
_OF_QT = ("qml6", "qml-qt6", "qml")  # as distributions call it
_NONE = "Nothing here shows a QML page: PySide6 brings pyside6-qml, and Qt its own viewer, qml"


class QmlPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        core.makers[_LANGUAGE] = self.show

    def show(self, path: str) -> str:
        """Open the window of a QML page. It ends with Stop, or as it is closed."""
        if not Trust().trusts(self._root):
            return "A QML page is a program: trust the folder first"
        file = self._root / path
        if not names_a_project_file(path) or not is_own_file(self._root, path) or not file.is_file():
            return f"{path} is no file of the project"
        if (viewer := self._viewer()) is None:
            return _NONE
        return answer_of(self._core.programs.run(Program([viewer, str(file)], self._root, environment_of(self._root))))

    def _viewer(self) -> str | None:
        if (python := environment_python(self._root)) is not None and (own := _beside(python)) is not None:
            return str(own)
        of_qt = next(filter(None, (programs.find(name, outside=[self._root]) for name in (_PYSIDE, *_OF_QT))), None)
        return of_qt or (str(tools.executable(_PYSIDE)) if tools.has(_PYSIDE) else None)


def _beside(python: pathlib.Path) -> pathlib.Path | None:
    return next((each for each in (python.with_name(_PYSIDE), python.with_name(f"{_PYSIDE}.exe")) if each.is_file()), None)


def activate(core: Core) -> None:
    QmlPlugin(core)
