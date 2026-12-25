"""The open Python files that name their own packages, and where uv put those: the checker looks there too, in a
project without an environment of its own."""

from __future__ import annotations

import logging
import pathlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from candide.core.core import Core
from candide.core.documents import Document
from candide.core.output import OutputEvent
from candide.core.python_env import names_its_needs
from candide.core.python_packages import packages_of
from candide.core.script_env import script_python
from candide.core.trust import Trust
from candide.core.workspace import environment_python

_LOGGER = logging.getLogger(__name__)


class OpenScripts:
    # simplify: every file is checked with the packages of all of them; a server for each script when two need
    # different versions of the same one.
    def __init__(self, core: Core, changed: Callable[[], None]):
        self._core, self._changed = core, changed
        self._found: dict[str, list[pathlib.Path]] = {}  # none for a script that did not run yet
        self._asks = ThreadPoolExecutor(1, "candide-open-scripts")
        self._unobserve = [core.documents.observe(self._document_event), core.output.observe(self._output_event)]

    def packages(self) -> list[pathlib.Path]:
        """The folders they are in."""
        return [folder for folders in list(self._found.values()) for folder in folders]

    def stop(self) -> None:
        for unobserve in self._unobserve:
            unobserve()
        self._asks.shutdown(wait=False, cancel_futures=True)

    def _document_event(self, event: str, document: Document | None) -> None:
        if event == "open" and document is not None and document.language == "python":
            self._asks.submit(self._ask, document.path)

    def _output_event(self, event: OutputEvent) -> None:
        """A script that ran has its packages."""
        if event.kind == "finish":
            self._asks.submit(self._ask_again)

    def _ask_again(self) -> None:
        for path in [path for path, folders in self._found.items() if not folders]:
            self._ask(path)

    def _ask(self, path: str) -> None:
        try:
            root = self._core.workspace.root
            if self._found.get(path) or not names_its_needs(root / path):
                return
            if environment_python(root) is not None or not Trust().trusts(root):
                return
            python = script_python(root / path, root)
            self._found[path] = packages_of(python.parent.parent) if python is not None else []
            if self._found[path]:
                self._core.post(self._changed)
        except Exception:
            _LOGGER.exception("the packages of %s are not known", path)
