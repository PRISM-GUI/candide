"""The files that are the project's own: those of its folder that git does not ignore. What the build writes and what was downloaded beside
the sources are not, whatever they are written in: no tool is asked for because of them, and no test of theirs is run."""

from __future__ import annotations

import logging
import subprocess
import threading
from collections.abc import Iterable
from typing import TYPE_CHECKING

from candide.core.trust import Trust

if TYPE_CHECKING:
    from candide.core.workspace import Workspace

_LOGGER = logging.getLogger(__name__)
_SECONDS = 10.0
_ASK = [
    "git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
    "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory",
]
_HERE = {"./"}  # the project is in a folder that is ignored itself: that says nothing of its files


class OwnFiles:
    """`core.own_files`: called, it lists them."""

    def __init__(self, workspace: Workspace):
        self._workspace = workspace
        self._ignored: frozenset[str] = frozenset()  # from the project's folder; a whole folder is one, ending in "/"
        self._known: set[str] = set()
        self._first: threading.Thread | None = None
        workspace.observe_repository(self._repository_came)

    def start(self) -> None:
        """As the folder opens, so that git looks while the files are listed. It runs in a trusted folder only."""
        root = self._workspace.root
        if not Trust().trusts(root) or not any((folder / ".git").exists() for folder in (root, *root.parents)):
            return
        self._first = threading.Thread(target=self._ask, name="candide-own-files", daemon=True)
        self._first.start()
        self._workspace.observe(self._changed)  # before all others, who ask for the files when they are told

    def _repository_came(self) -> None:
        """Or went, or another did below."""
        if self._first is None:
            self.start()
        else:
            self._ask()

    def __call__(self) -> list[str]:
        if self._first is not None:
            self._first.join(_SECONDS)
        files = self._workspace.files()
        return [path for path in files if not _is_in(path, self._ignored)] if self._ignored else files

    def ignored_with(self, files: Iterable[str]) -> list[str]:
        """What git ignores, file or folder, that holds one of `files`."""
        return sorted({found for path in files if (found := _holder(path, self._ignored))})

    def _changed(self, paths: set[str]) -> None:
        """On the watcher's thread. A build that goes on writing in an ignored folder asks nothing of git."""
        new = {path for path in paths if path not in self._known and not _is_in(path, self._ignored)}
        if new or any(path.rpartition("/")[2] == ".gitignore" for path in paths):
            self._ask()

    def _ask(self) -> None:
        try:
            done = subprocess.run(_ASK, cwd=self._workspace.root, capture_output=True, timeout=_SECONDS, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            _LOGGER.warning("git does not say what it ignores", exc_info=True)
            return
        said = {path.decode("utf-8", "surrogateescape") for path in done.stdout.split(b"\0")} - {""} if done.returncode == 0 else set()
        self._ignored = frozenset() if said & _HERE else frozenset(said)
        self._known = set(self._workspace.files())


def _is_in(path: str, ignored: frozenset[str]) -> bool:
    return bool(_holder(path, ignored))


def _holder(path: str, ignored: frozenset[str]) -> str:
    """Itself or the folder above it that is ignored; "" for none."""
    if path in ignored:
        return path
    end = path.find("/") + 1
    while end:
        if path[:end] in ignored:
            return path[:end]
        end = path.find("/", end) + 1
    return ""
