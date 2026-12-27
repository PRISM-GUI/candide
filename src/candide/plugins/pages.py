"""Run File on an HTML page serves it on this computer and opens it in the browser: the page shows itself again when it, or a
file it uses, changes, and its scripts and its fetch work as on a web site."""

from __future__ import annotations

import pathlib
import sys

from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.files import is_own_file
from candide.core.trust import Trust
from candide.core.workspace import names_a_project_file
from candide.plugins.run import Program, exit_line

_LANGUAGE = "html"
_KEY = "page"  # the program that serves a page, which goes on beside the user's own
_SERVER = "candide.core.page_server"
_NO_BROWSER = "--no-browser"


class PagesPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        core.makers[_LANGUAGE] = self.show

    def show(self, path: str) -> str:
        """Serve a page of the project and open it in the browser. It shows itself again when it, or a file it uses, is saved,
        and ends with Stop."""
        if not Trust().trusts(self._root):
            return "A page runs its scripts in your browser: trust the folder first"
        file = self._root / path
        if not names_a_project_file(path) or not is_own_file(self._root, path) or not file.is_file():
            return f"{path} is no file of the project"
        finished = self._core.programs.beside(Program(argv_of(self._root, path), self._root, {}), _KEY)
        return f"{path} is no longer served" if finished.cancelled else exit_line(finished)


def opens_the_browser(title: str) -> bool:
    """Whether a run of this title serves a page that is open in the browser already."""
    return f" -m {_SERVER} " in title and not title.endswith(_NO_BROWSER)


def argv_of(root: pathlib.Path, path: str) -> list[str]:
    """What serves the page: Candide's own Python, which opens no browser when an agent asked for it."""
    return [sys.executable, "-P", "-m", _SERVER, str(root), path, *([_NO_BROWSER] if CALLER.get() is not None else [])]


def activate(core: Core) -> None:
    PagesPlugin(core)
