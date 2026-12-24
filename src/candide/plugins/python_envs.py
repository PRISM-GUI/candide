"""The project's Python environment: what it is, and making one. A thread sees one come or go, whoever made
it (`uv sync` in a terminal too), and the language server follows."""

from __future__ import annotations

import logging
import pathlib
import re
import threading
from collections.abc import Callable
from contextlib import contextmanager
from typing import NamedTuple

from candide.core.ansi import strip_ansi
from candide.core.core import Core
from candide.core.python_env import (
    FOLDER, PythonProject, Replacing, creation, installation, is_incomplete, mark_incomplete, read_project, uv_program, version_of,
)
from candide.core.trust import Trust
from candide.core.workspace import environment_python
from candide.plugins.lsp_language import LspLanguage
from candide.plugins.meson_jobs import Finished, Jobs

_LOGGER = logging.getLogger(__name__)
_SECONDS = 2.0  # between two looks at the project's folder
_LAST_SECONDS = 5.0  # what is being made has to stop when the project closes
_KEY = "python"


class Environment(NamedTuple):
    python: pathlib.Path | None  # None: the project has none
    version: str = ""
    incomplete: bool = False  # making it stopped before its packages were all installed

    @property
    def folder(self) -> str:
        return self.python.parent.parent.name if self.python else ""


def environment_of(root: pathlib.Path) -> Environment:
    python = environment_python(root)
    return Environment(python, version_of(python), is_incomplete(python.parent.parent)) if python else Environment(None)


def _end(finished: Finished) -> str:
    return "cancelled" if finished.cancelled else "done" if finished.exit_code == 0 else f"failed with code {finished.exit_code}"


def _reason(finished: Finished) -> str:
    """The error itself: pip and uv end on a hint, or a frame of the build's traceback."""
    said = [strip_ansi(line).strip() for line in finished.lines]
    errors = [line for line in said if re.match(r"(\w*Error|error|ERROR|[×x] .*)\b", line)]
    return next(reversed(errors or [line for line in said if line]), "it failed")


class PythonEnvs:
    def __init__(self, core: Core):
        self._core = core
        self.root = core.workspace.root
        self._jobs = Jobs(core.runner, core.output, summarize=_end)
        self._making = threading.Lock()
        self._observers: list[Callable[[], None]] = []
        self._wake, self._stopped = threading.Event(), False
        self._cancelled = False  # what runs under _making
        self.current = environment_of(self.root)
        core.commands.command("python.environment")(self.environment)
        core.commands.command("python.create_environment", mutating=True)(self.create)
        self._thread = threading.Thread(target=self._watch, name="candide-python-env", daemon=True)
        self._thread.start()

    def project(self) -> PythonProject | None:
        return read_project(self.root)

    @property
    def making(self) -> bool:
        return self._making.locked()

    def environment(self) -> dict:
        """The project's Python environment. {folder, python, version}: empty without one; `choices`: what can be
        installed with it (extras, dependency groups, requirements files); `uv`: whether it is there to make one."""
        now, project = environment_of(self.root), self.project()
        return {
            "folder": now.folder, "python": str(now.python or ""), "version": now.version,
            "choices": list(project.choices) if project else [], "suggested": list(project.suggested) if project else [],
            "uv": uv_program() is not None,
        }

    def commands(self, include: list[str], version: str = "", itself: bool = True) -> list[list[str]]:
        project = self.project()
        if project is None:
            raise ValueError("this is not a Python project: no [project] in pyproject.toml, no setup.py, no requirements.txt")
        return creation(self.root, project, uv=uv_program(), version=version, with_=tuple(include), itself=itself)

    def create(self, include: list[str] | None = None, version: str = "", install_project: bool = True) -> str:
        """Make the project's .venv and install its needs. One that is there is replaced once the new one is ready. `include`: extras, dependency groups or requirements files (python.environment lists them; those
        for development and tests by default). `version`: of Python, "3.13". `install_project`: the project itself too, editable."""
        if not Trust().trusts(self.root):
            raise ValueError("installing a project runs its code: trust the folder first")
        project = self.project()
        wanted = list(project.suggested) if include is None and project else include or []
        commands = self.commands(wanted, version, install_project)
        with self._alone():
            finished, kept = self._replace(commands) if "--clear" in commands[0] else (self._run(commands), False)
            if not (done := finished.exit_code == 0) and not kept:
                mark_incomplete(self.root / FOLDER)
        self.look()
        if done:
            made = environment_of(self.root)
            return f"Python {made.version} in {made.folder}"
        end = "Stopped" if finished.cancelled else f"The environment is not ready: {_reason(finished)}"
        return f"{end}. The one from before is still there" if kept else end

    def _replace(self, commands: list[list[str]]) -> tuple[Finished, bool]:
        """How it ended, and whether the environment is the one from before."""
        with Replacing(self.root) as replacing:
            finished = self._run(commands)
            if finished.exit_code == 0:
                replacing.finished()
            return finished, replacing.set_aside

    def install(self, package: str) -> None:
        """Add a package to the project's environment, never to the Python Candide runs on. ValueError says why not."""
        if not Trust().trusts(self.root):
            raise ValueError("installing a package runs its code: trust the folder first")
        python = environment_of(self.root).python
        if python is None:
            raise ValueError("this project has no Python environment")
        with self._alone():
            finished = self._run([installation(python, package, uv=uv_program())])
        if finished.cancelled:
            raise ValueError("Stopped")
        if finished.exit_code != 0:
            raise ValueError(f"{package} is not installed: {_reason(finished)}")

    def cancel(self) -> None:
        """Stops making the environment, or adding to it."""
        self._cancelled = True
        self._jobs.cancel_all()

    @contextmanager
    def _alone(self):
        if not self._making.acquire(blocking=False):
            raise ValueError("an environment is being made already")
        self._cancelled = False
        try:
            self._tell()
            yield
        finally:
            self._making.release()
            self._tell()

    def _run(self, commands: list[list[str]]) -> Finished:
        # One that is active around Candide, or named by the user's shell, is not this project's.
        env = {"VIRTUAL_ENV": "", "UV_PROJECT_ENVIRONMENT": "", "PYTHONPATH": ""}
        for argv in commands:
            if self._cancelled or self._stopped:
                return Finished(-1, True, 0.0, ())
            finished = self._jobs.run(_KEY, argv, self.root, cancellable=True, env=env)
            if finished.exit_code != 0:
                break
        return finished

    def observe(self, changed: Callable[[], None]) -> Callable[[], None]:
        self._observers.append(changed)
        return lambda: self._observers.remove(changed)

    def look(self) -> None:
        """Any thread: looks at the project's folder now."""
        self._wake.set()

    def _watch(self) -> None:
        while not self._stopped:
            self._wake.wait(_SECONDS)
            self._wake.clear()
            try:
                if not self._stopped and not self.making:  # half made, it has no packages yet
                    self._look()
            except Exception:
                _LOGGER.exception("looking for the project's Python environment failed")

    def _look(self) -> None:
        now = environment_of(self.root)
        if now == self.current:
            return
        self.current = now
        provider = self._core.code_model.provider_of("python")
        if isinstance(provider, LspLanguage):
            self._core.post(provider.restart)
        self._tell()

    def _tell(self) -> None:
        for observer in list(self._observers):
            observer()

    def stop(self) -> None:
        self._stopped = True
        self._wake.set()
        self.cancel()
        if self._making.acquire(timeout=_LAST_SECONDS):  # the environment from before is put back
            self._making.release()


def activate(core: Core):
    plugin = PythonEnvs(core)
    core.python_envs = plugin
    return plugin.stop
