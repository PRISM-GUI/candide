"""Mistakes in the project's GitHub workflows, found by actionlint as one types them, rather than by GitHub once they are pushed.
What it reads of the project is in its own folder; it runs nothing of it, and uses no network."""

from __future__ import annotations

import logging
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from candide.core import setup, tools, workflow_checks
from candide.core.core import Core
from candide.core.documents import Document
from candide.core.facts import Fact
from candide.core.files import is_own_file, project_text
from candide.core.location import Location, Position, Range
from candide.core.spelling import NoProgram
from candide.core.trust import Trust

_LOGGER = logging.getLogger(__name__)
SOURCE = "actionlint"
_FOLDER = ".github/workflows"  # where GitHub reads them, and only there
_REST_SECONDS = 0.5  # after the last letter
_MOST_FILES = 200
_MOST_LETTERS = 1 << 20  # a longer text is no workflow
_NONE = "actionlint, which finds mistakes in GitHub workflows, is not installed: File > Set Up Tools has it"
_TOO_LONG = "Too long to be checked: over 1 MB"


class WorkflowsPlugin:
    """The workflows checked on a worker of its own: the first as the project opens, then each one as it is typed in or saved."""

    def __init__(self, core: Core):
        self._core = core
        self._lock = threading.Lock()
        self._soon: dict[str, threading.Timer] = {}  # by path, the check that waits for the typing to stop
        self._told = False  # that the program fails, once
        self._left_out_told = False  # that some workflows are not read, once
        self._stopped = False
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-workflows")
        self._unsubscribe = [core.documents.observe(self._document_event), core.workspace.observe(self._files_changed)]
        for name, function, mutating in (
            ("workflows.check", self.check, False),
            ("workflows.install", self.install, True),
        ):
            core.commands.command(name, mutating=mutating)(function)
        core.tool_checks.append(self._tool_checks)
        self.check_all()

    @property
    def is_wanted(self) -> bool:
        """The project has a workflow, and the program that finds its mistakes is not there."""
        return bool(self._paths()) and self._program() is None

    def check_all(self) -> None:
        """Every workflow of the project, on the worker: as the project opens, and once the program is installed."""
        self._submit(self._all)

    def check(self) -> list[str]:
        """The mistakes in the project's workflows, as `path:line: severity: message`, read from the document of an open one."""
        self._program_or_raise()
        return [f"{path}:{each.line + 1}: {each.severity}: {each.message}" for path in self._paths() for each in self._asked_of(path)]

    def install(self) -> str:
        """Install actionlint, which finds mistakes in GitHub workflows, and shellcheck, which reads their scripts."""
        for package in workflow_checks.PACKAGES:
            tools.install(package)
        self.check_all()
        return f"{workflow_checks.NAME} is installed"

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for timer in self._soon.values():
                timer.cancel()
            self._soon.clear()
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._worker.shutdown(wait=False, cancel_futures=True)

    # What comes to be checked

    def _all(self) -> None:  # worker thread
        if self._program() is None:
            return  # nothing at all runs in a project without the program
        for path in self._paths():
            self._check(path)

    def _document_event(self, event: str, document: Document | None) -> None:
        if document is None or not workflow_checks.is_workflow(document.path):
            return
        self._later(document.path)  # also once it is closed: what was typed may not be what was saved

    def _files_changed(self, paths: set[str]) -> None:
        """Those that changed on disk, but for one an open document has the text of: what the user types wins."""
        for path in sorted(each for each in paths if workflow_checks.is_workflow(each)):
            if self._core.documents.get(path) is not None:
                continue
            if (self._core.workspace.root / path).is_file():
                self._later(path)
            else:
                self._core.facts.replace(SOURCE, path, [])  # gone: its problems go with it

    def _later(self, path: str) -> None:
        """In a moment: not at each letter."""
        with self._lock:
            if (previous := self._soon.pop(path, None)) is not None:
                previous.cancel()
            if self._stopped:
                return
            self._soon[path] = timer = threading.Timer(_REST_SECONDS, lambda: self._time_is_up(path, timer))
        timer.daemon = True
        timer.start()

    def _time_is_up(self, path: str, timer: threading.Timer) -> None:
        with self._lock:
            if self._soon.get(path) is not timer or self._stopped:
                return  # another letter came, or the project closed
            del self._soon[path]
        self._submit(self._check, path)

    def _submit(self, work: Callable[..., None], *arguments: str) -> None:
        with self._lock:  # stop() ends the worker after it said so
            if not self._stopped:
                self._worker.submit(work, *arguments).add_done_callback(self._ended)

    def _ended(self, done: Future) -> None:
        if not done.cancelled() and (error := done.exception()) is not None and not self._stopped:
            self._said_once(error)

    # What is said of it

    def _check(self, path: str) -> None:  # worker thread
        if self._program() is None:
            return  # nothing at all runs in a project without the program
        document = self._core.documents.get(path)
        version = document.version if document is not None else None
        text = document.text if document is not None else self._text_of(path)
        if text is None:
            self._core.facts.replace(SOURCE, path, [])
            return
        if len(text) > _MOST_LETTERS:
            self._core.facts.replace(SOURCE, path, [self._too_long(path)])
            return
        try:
            mistakes = self._asked(path, text)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            self._said_once(error)
            return
        if self._changed_since(path, version):
            return  # the next check says of the text as it is now
        self._core.facts.replace(SOURCE, path, [self._fact(path, each) for each in mistakes])
        if document is None and not (self._core.workspace.root / path).is_file():
            self._core.facts.replace(SOURCE, path, [])  # deleted meanwhile: nobody will say so again

    def _changed_since(self, path: str, version: int | None) -> bool:
        document = self._core.documents.get(path)
        return (document.version if document is not None else None) != version

    def _fact(self, path: str, mistake: workflow_checks.Mistake) -> Fact:
        start = Position(mistake.line, mistake.begin)
        return Fact(
            kind="diagnostic",
            location=Location(path, Range(start, Position(mistake.line, mistake.end))),
            source=SOURCE,
            version=None,
            message=mistake.message,
            data={"severity": mistake.severity, "notes": [], "column": mistake.begin},
        )

    def _too_long(self, path: str) -> Fact:
        """At its first line: nothing of the file was read, so no mistake of it is known."""
        start = Position(0, 0)
        return Fact(
            kind="diagnostic",
            location=Location(path, Range(start, start)),
            source=SOURCE,
            version=None,
            message=_TOO_LONG,
            data={"severity": "warning", "notes": [], "column": 0},
        )

    def _said_once(self, error: Exception) -> None:
        """Once, though each letter would say it again."""
        with self._lock:
            if self._told:
                return
            self._told = True
        _LOGGER.error("actionlint did not read a workflow: %s", error)

    # What it needs

    def _asked_of(self, path: str) -> list[workflow_checks.Mistake]:
        document = self._core.documents.get(path)
        text = document.text if document is not None else self._text_of(path)
        return [] if text is None or len(text) > _MOST_LETTERS else self._asked(path, text)

    def _asked(self, path: str, text: str) -> list[workflow_checks.Mistake]:
        found = self._program_or_raise()
        root = self._core.workspace.root
        return workflow_checks.check(found, workflow_checks.shellcheck(root), root if Trust().trusts(root) else None, path, text)

    def _program(self) -> str | None:
        return workflow_checks.program(self._core.workspace.root)

    def _program_or_raise(self) -> str:
        if (found := self._program()) is None:
            raise NoProgram(_NONE)
        return found

    def _paths(self) -> list[str]:
        """The project's workflows, those GitHub runs and no other file: none behind a link, which could lead anywhere."""
        if not is_own_file(self._core.workspace.root, _FOLDER):
            return []
        try:
            names = sorted(each.name for each in (self._core.workspace.root / _FOLDER).iterdir() if each.is_file())
        except OSError:
            return []  # this project has none
        paths = [path for path in (f"{_FOLDER}/{name}" for name in names) if workflow_checks.is_workflow(path)]
        self._said_left_out(len(paths))
        return paths[:_MOST_FILES]

    def _said_left_out(self, found: int) -> None:
        """Once, though every look at the folder would say it again."""
        if found <= _MOST_FILES:
            return
        with self._lock:
            if self._left_out_told:
                return
            self._left_out_told = True
        _LOGGER.warning("%s workflows here: the first %s are read, %s are left out", found, _MOST_FILES, found - _MOST_FILES)

    def _text_of(self, path: str) -> str | None:
        return project_text(self._core.workspace.root, {}, path)

    def _tool_checks(self) -> list[setup.Check]:
        """Only a project with a workflow is told of it."""
        if not self._paths():
            return []
        return [
            setup.Check(
                workflow_checks.NAME,
                "Finds mistakes in GitHub workflows before they are pushed",
                self._program() or "",
                fix=setup.OwnCommand("workflows.install"),
            )
        ]


def activate(core: Core):
    plugin = WorkflowsPlugin(core)
    core.workflows = plugin
    return plugin.stop
