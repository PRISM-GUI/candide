"""The commit that broke a test: it is run, as the commit writes it, on each commit of a copy of the repository made elsewhere."""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from candide.core.breaking_commit import Commit, Found, search
from candide.core.build_system import NO_BUILD_FOLDER, SET_UP, TRIED, build_system
from candide.core.core import Core
from candide.core.files import is_own_file
from candide.core.runner import RunHandle
from candide.core.syntax_download import default_folder
from candide.core.trust import Trust
from candide.plugins.breaking_build import CMakeTrier, MesonTrier
from candide.plugins.breaking_node import NodeTrier
from candide.plugins.breaking_pytest import PytestTrier
from candide.plugins.breaking_toolchain import CargoTrier, GoTrier
from candide.plugins.git import Git
from candide.plugins.git_model import log_records
from candide.plugins.pytest_settings import django_env
from candide.plugins.pytest_tests import CHANNEL, refuse_option

_LOG = ("git", "log", "-z", "--first-parent", "-n", "1000", "--date=short", "--format=%H%x00%ad%x00%s")
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_NO_HISTORY = "There is no history to look in"
_NO_TRUST = "Trying older commits runs their code: trust the folder first"
_STOPPED = "Stopped"
_BUSY = "It looks for the commit that broke another test: stop that first"
_ANSWERS = {True: "passes", False: "fails", None: "does not tell"}
_TOOLCHAIN_TRIERS = {"cargo": CargoTrier, "go": GoTrier, "node": NodeTrier}  # one tool runs their tests itself, as the project's plugin has it
_LONG = 600.0  # seconds a copy or a checkout may take
_FOLDER = "candide-commits-"
_LEFT_AFTER = 2 * 24 * 3600.0  # seconds: a folder of a search that old is of a Candide that was killed


class Trier(Protocol):
    """One way of trying a commit: pytest's test, or a test of a build. They all have these, and nothing else."""

    source: str  # the folder of the project that is run there; "" for pytest's tests

    def refusal(self, copy: pathlib.Path) -> str: ...

    def try_commit(self, commit: Commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]: ...

    def why(self, lines: Sequence[str]) -> str: ...


class Stopped(Exception):
    """The user pressed Stop: no commit is looked at again."""


class BreakingCommitPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._git = Git(self._root)
        self._found: tuple[str, Found] | None = None
        self._observers: list[Callable[[str, Found], None]] = []
        self._one = threading.Lock()  # a search at a time
        self._stopped = threading.Event()
        self._running: RunHandle | None = None
        core.commands.command("tests.find_breaking_commit", mutating=True)(self.find)

    def observe(self, callback: Callable[[str, Found], None]) -> Callable[[], None]:
        """Told, with the test's name, on the thread that ran the commits."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    @property
    def found(self) -> tuple[str, Found] | None:
        """The last answer, and the name of the test it is about, for the window."""
        return self._found

    def find(self, name: str) -> str:
        """Which commit broke the test `name`: one of Meson's or CMake's, of the active build folder, one of Cargo's, Go's or
        Node's, else pytest's (`file.py::test`, or a file). It is run on the commits before, in a copy of the repository, so
        that neither the user's files nor `.git` are touched."""
        if not Trust().trusts(self._root):
            return _NO_TRUST
        refuse_option(name)
        trier = self._trier(name)
        if isinstance(trier, str):
            return trier
        if not self._one.acquire(blocking=False):
            return _BUSY
        try:
            self._stopped.clear()
            return self._found_in(name, trier)
        finally:
            self._one.release()

    def stop(self) -> bool:
        """Ends the search, whatever it is doing; False when there is none."""
        if not self._one.locked():
            return False
        self._stopped.set()
        if (running := self._running) is not None:
            running.cancel()
        return True

    def _trier(self, name: str) -> Trier | str:
        """What tries a commit for `name`; a sentence when it is no test of the project."""
        system = build_system(self._core)
        model = self._core.commands.run(f"{system}.model") if system in TRIED else None
        if model is not None and any(test.name == name for test in model.tests):
            try:
                return self._build_trier(system, model, name)
            except ValueError as refused:
                return str(refused)
        path = name.partition("::")[0]
        if is_own_file(self._root, path) and (self._root / path).is_file():
            return PytestTrier(self._root, path, name, self._run, django_env(self._root, self._core.workspace.files()))
        return NO_BUILD_FOLDER if system in SET_UP and model is None else f"{name} is no test of the project"

    def _build_trier(self, system: str, model, name: str) -> Trier:
        """The test of `name` as its build or its tool declares it: a build names its tests in its own files, commit by commit."""
        if toolchain := _TOOLCHAIN_TRIERS.get(system):
            return toolchain(self._core, system, name, self._run)
        return (MesonTrier if system == "meson" else CMakeTrier)(self._core, system, name, model, self._run)

    def _found_in(self, name: str, trier: Trier) -> str:
        commits = self._commits()
        if not commits:
            return _NO_HISTORY
        output = self._core.output
        run, said = output.start(f"Looking for the commit that broke {name}", CHANNEL, self._root), _STOPPED
        try:
            said = self._told(name, trier, commits, lambda line: output.write(run, [line]))
        finally:
            output.finish(run, said)
        return said

    def _told(self, name: str, trier: Trier, commits: Sequence[Commit], say: Callable[[str], None]) -> str:
        with tempfile.TemporaryDirectory(prefix=_FOLDER, dir=_place(), ignore_cleanup_errors=True) as folder:
            try:
                found = self._search(name, trier, commits, pathlib.Path(folder).resolve(), say)
            except Stopped:
                return _STOPPED
        self._keep(name, found)
        return found.said

    def _commits(self) -> list[Commit]:
        """The commits of the branch checked out, newest first, the first parents only; none without a repository."""
        code, out, _err = self._git._run(list(_LOG), _LONG)
        return [Commit(*record) for record in log_records(out, 3) if _SHA.fullmatch(record[0])] if code == 0 else []

    def _search(self, name: str, trier: Trier, commits: Sequence[Commit], folder: pathlib.Path, say: Callable[[str], None]) -> Found:
        copy = folder / "copy"
        if not self._copied(copy):
            return Found((), None, 0, "The repository could not be copied")
        if why := trier.refusal(copy):
            return Found((), None, 0, why)
        in_copy, where = Git(copy), copy / self._git.prefix() / trier.source
        told: dict[str, tuple[bool | None, list[str]]] = {}

        def passes(commit: Commit) -> bool | None:
            answer, _lines = told[commit.sha] = self._try(in_copy, trier, commit, folder, where)
            say(f"{commit.sha[:8]} of {commit.date} {_ANSWERS[answer]}: {commit.subject}")
            return answer

        found = search(commits, passes)
        return found._replace(said=_with_why(told.get(commits[0].sha), found.said, trier.why))

    def _copied(self, copy: pathlib.Path) -> bool:
        """A copy of the repository, which borrows its objects, checks nothing out and brings no hook of the user's."""
        top = self._git._run(["git", "rev-parse", "--show-toplevel"])[1].strip() or str(self._root)
        return self._git._run(["git", "clone", "-q", "--shared", "--no-checkout", "--template=", top, str(copy)], _LONG)[0] == 0

    def _try(self, in_copy: Git, trier: Trier, commit: Commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        """Whether the test passes at `commit`, in `where`, the copy of the project there; and what it printed."""
        if in_copy._run(["git", "checkout", "-q", "--force", "--detach", commit.sha], _LONG)[0] != 0:
            return None, []  # a commit that cannot be checked out tells nothing
        return trier.try_commit(commit, folder, where)

    def _run(self, argv: list[str], cwd: pathlib.Path, env: dict[str, str], seconds: float) -> tuple[int, list[str]]:
        """Beside what the user runs, which goes on. One that does not end tells nothing."""
        if self._stopped.is_set():
            raise Stopped
        lines: list[str] = []
        handle = self._running = self._core.runner.run(argv, cwd, lines.append, env)
        if self._stopped.is_set():  # pressed while it was started
            handle.cancel()
        try:
            code = handle.wait(seconds)
        except subprocess.TimeoutExpired:
            handle.cancel()
            code = -1
        finally:
            self._running = None
        if self._stopped.is_set():
            raise Stopped
        return code, lines

    def _keep(self, name: str, found: Found) -> None:
        self._found = (name, found)
        for told in list(self._observers):
            told(name, found)


def _place() -> pathlib.Path:
    """Where commits are built: Candide's cache, on the disk. The system's temporary folder is often in memory, and a build takes gigabytes."""
    place = default_folder().parent / "commits"
    place.mkdir(parents=True, exist_ok=True)
    for left in place.glob(f"{_FOLDER}*"):
        if time.time() - left.stat().st_mtime > _LEFT_AFTER:
            shutil.rmtree(left, ignore_errors=True)
    return place


def _with_why(head: tuple[bool | None, list[str]] | None, said: str, why_of: Callable[[Sequence[str]], str]) -> str:
    """`said`, and why the last commit could not run the test."""
    if head is None or head[0] is not None:
        return said
    why = why_of(head[1])
    return f"{said}: {why}" if why else said


def activate(core: Core) -> None:
    core.breaking = BreakingCommitPlugin(core)
