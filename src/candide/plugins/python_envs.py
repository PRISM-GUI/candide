"""The project's Python environment: what it is, and making one. A thread sees one come or go, whoever made
it (`uv sync` in a terminal too), and the language server follows."""

from __future__ import annotations

import logging
import os
import pathlib
import re
import tempfile
import threading
from collections.abc import Callable
from contextlib import contextmanager
from functools import lru_cache
from typing import NamedTuple

from candide.core import build_limit, old_builds, python_workspace, ready_made, system_python
from candide.core.ansi import strip_ansi
from candide.core.core import Core
from candide.core.missing_library import command_for, wrapped_library
from candide.core.packages_named import of_pypi
from candide.core.python_choice import candidates, choose, folder_of
from candide.core.python_env import (
    FOLDER, PythonProject, Replacing, can_be_installed, creation, installation, installations, installing_itself, installed_at, is_incomplete, is_of, is_making, mark_incomplete, pyproject_of, python_of, read_project,
    sees_the_system, takes, uv_program, version_of,
)
from candide.core.python_folder import packages_side_by_side, python_folder
from candide.core.python_needs import Installed, changed_at, is_noted, is_outdated, needs_of, read_note, write_note
from candide.core.python_packages import lacking, requirement, wanted_as
from candide.core.setup import package_manager
from candide.core.trust import Trust
from candide.core.workspace import environment_python
from candide.plugins.lsp_language import LspLanguage
from candide.plugins import maturin
from candide.plugins.meson_jobs import Finished, Jobs
from candide.plugins.python_compiled import Compiled, CompiledWatch
from candide.plugins.python_packages import PythonPackages

_LOGGER = logging.getLogger(__name__)
_SECONDS = 2.0  # between two looks at the project's folder
_LAST_SECONDS = 5.0  # what is being made has to stop when the project closes
_KEY = "python"
_LAST = 400  # lines of a failed installation in which the missing library is named
_MOST_LACKED = 4  # of what old packages use to be built and do not ask for: put in one after the other
_INSTALLED = "The project's dependencies are installed"


class Environment(NamedTuple):
    python: pathlib.Path | None  # None: the project has none
    version: str = ""
    incomplete: bool = False  # making it stopped before its packages were all installed
    outdated: bool = False  # the project asks for other packages since
    changed_at: float = 0.0  # its packages, or what the project asks for
    lacking: tuple[str, ...] = ()  # what the project asks for, of an environment Candide did not make
    is_project: bool = False  # the folder is a Python project's

    @property
    def folder(self) -> str:
        return folder_of(self.python).name if self.python else ""


def environment_of(root: pathlib.Path) -> Environment:
    """`root`: the folder that is opened."""
    opened, python, root = root, environment_python(root), python_folder(root)
    if python is None:
        return Environment(None, is_project=read_project(root) is not None)
    folder, project = folder_of(python), read_project(root)
    ours = folder == root / FOLDER  # another's notes are of what another project asks for
    changed, incomplete = changed_at(root, folder, project), ours and is_incomplete(folder)
    kept_by_another = project is None or incomplete or (ours and (is_noted(folder) or project.by_uv))
    lacks = () if kept_by_another else _lacking(opened, root, folder, changed)
    outdated = bool(lacks) or (ours and is_outdated(root, folder, project))
    return Environment(python, version_of(python), incomplete, outdated, changed, lacks, project is not None)


@lru_cache(maxsize=4)
def _lacking(opened: pathlib.Path, root: pathlib.Path, folder: pathlib.Path, _changed_at: float) -> tuple[str, ...]:
    """Read again when the packages or the project's files changed: the folder is looked at every two seconds."""
    project = read_project(root)
    return of_pypi(opened, root, project, lacking(root, project, folder)) if project else ()


def _end(finished: Finished) -> str:
    return "cancelled" if finished.cancelled else "done" if finished.exit_code == 0 else f"failed with code {finished.exit_code}"


_WHY_NO_SOLUTION = re.compile(r"Because (.{1,300}?),? we can conclude")  # uv's own words, newer and older


def _reason(finished: Finished) -> str:
    """The error itself: pip and uv end on a hint, or a frame of the build's traceback."""
    said = [strip_ansi(line).strip() for line in finished.lines]
    errors = [line for line in said if re.match(r"(\w*Error|error|ERROR|[×x] .*)\b", line)]
    reason = next(reversed(errors or [line for line in said if line]), "it failed")
    if reason.startswith("error: Command '["):  # the whole command of the compiler, which said why before
        reason = next((f"error: {line.partition('fatal error: ')[2]}" for line in said if "fatal error: " in line), reason)
    why = _WHY_NO_SOLUTION.search(" ".join(said)) if "No solution found" in reason else None
    return f"{reason.rstrip(':')}: {why[1]}" if why else reason


def _lacks(finished: Finished) -> Lacks | None:
    """The library of this computer without which a package is not compiled, when the command that installs it is known."""
    library = wrapped_library(finished.lines[-_LAST:])
    command = command_for(library, package_manager()) if library else None
    package = ready_made.not_built(map(strip_ansi, finished.lines))
    return Lacks(package[0] if package else "", library.name, command) if command else None


class TooOld(NamedTuple):
    package: str  # and its version
    python: str  # the last it was made for


class Lacks(NamedTuple):
    package: str  # the one that is compiled, "" when it is not known
    library: str
    command: str  # that installs it


class PythonEnvs:
    def __init__(self, core: Core):
        self._core = core
        self.root = core.workspace.root
        self._jobs = Jobs(core.runner, core.output, summarize=_end)
        self._making, self._looking = threading.Lock(), threading.Lock()
        self._observers: list[Callable[[], None]] = []
        self._wake, self._stopped = threading.Event(), False
        self._cancelled = False  # what runs under _making
        self.too_old: TooOld | None = None  # what the last environment could not be made with
        self.newer_uv = ""  # the version of uv the project asks for, when this one is older
        self.made = False  # whether `create` made what it was last asked to
        self.to_fetch = ""  # the Python it was to be made with, when it is not on this computer and uv can get it
        self.compiled: Compiled | None = None  # what the environment being made waits for
        self.lacks: Lacks | None = None  # what the last installation did not find on this computer
        self.current = environment_of(self.root)
        self._packages_seen = self._packages_served = self._packages_at()
        core.commands.command("python.environment")(self.environment)
        core.commands.command("python.create_environment", mutating=True)(self.create)
        core.commands.command("python.choose_environment", mutating=True)(self.choose)
        self._thread = threading.Thread(target=self._watch, name="candide-python-env", daemon=True)
        self._thread.start()

    @property
    def folder(self) -> pathlib.Path:
        """Where the Python project is: the root, or a folder below it."""
        return python_folder(self.root)

    def project(self) -> PythonProject | None:
        return read_project(self.folder) or packages_side_by_side(self.folder)

    @property
    def making(self) -> bool:
        return self._making.locked()

    def environment(self) -> dict:
        """The project's Python environment. {folder, python, version}: empty without one; `choices`: what can be
        installed with it (extras, dependency groups, requirements files); `uv`: whether it is there to make one;
        `others`: the environments there are to choose from; `outdated`: the project's dependencies changed since; `lacking`: those it does not have, when Candide
        did not make it."""
        now, project = environment_of(self.root), self.project()
        return {
            "folder": now.folder, "python": str(now.python or ""), "version": now.version,
            "others": [str(folder) for folder in candidates(self.root, self.folder) if now.python is None or folder != folder_of(now.python)],
            "choices": list(project.choices) if project else [], "suggested": list(project.suggested) if project else [],
            "uv": uv_program() is not None, "outdated": now.outdated, "lacking": list(now.lacking),
        }

    def commands(self, include: list[str], version: str = "", itself: bool = True, keep: bool = False, system: str = "") -> list[list[str]]:
        project = self.project() or PythonProject()  # notebooks or scripts alone: it begins empty
        return creation(
            self.folder, project, uv=uv_program(), version=version, with_=tuple(include), itself=itself, keep=keep, most=self._most_at_once, system=system
        )

    def members(self) -> tuple[str, ...]:
        """The packages of the project's workspace: their folders, from its own."""
        return python_workspace.members(self.folder, pyproject_of(self.folder), pyproject_of)

    def create(
        self, include: list[str] | None = None, version: str = "", install_project: bool = True, download_python: bool = False,
        system_packages: bool = False,
    ) -> str:
        """Make the project's .venv and install its needs. One that is there is replaced once the new one is ready. `include`: extras, dependency groups or requirements files (python.environment lists them; those
        for development and tests by default). `version`: of Python, "3.13". `install_project`: the project itself too, editable.
        `download_python`: uv may get that Python when it is not on this computer, even where it is set up not to do it unasked, as Fedora's.
        `system_packages`: the environment sees the modules that come with the packages of the system's own Python, `rpm` or `gi` say."""
        if not Trust().trusts(self.root):
            raise ValueError("installing a project runs its code: trust the folder first")
        self.made = False
        system = self._system_python(system_packages, version)
        project = self.project()
        wanted = list(project.suggested) if include is None and project else include or []
        commands = self.commands(wanted, version, install_project, system=system)
        more = {"UV_PYTHON_DOWNLOADS": "automatic"} if download_python else {}
        with self._alone():
            finished, kept = self._replace(commands, more) if "--clear" in commands[0] else (self._run(commands, more), False)
            self.made = done = finished.exit_code == 0
            if done:
                choose(self.root, None)  # the new one is the one to use
                self._note(wanted, install_project)
            elif not kept:
                mark_incomplete(self.folder / FOLDER)
        self.look()
        if done:
            made = environment_of(self.root)
            return f"Python {made.version} in {made.folder}"
        self.too_old = None if finished.cancelled else self._too_old(finished, project or PythonProject())
        end = "Stopped" if finished.cancelled else f"The environment is not ready: {_reason(finished)}"
        return f"{end}{self._why()}. The one from before is still there" if kept else f"{end}{self._why()}"

    def _why(self) -> str:
        return f" ({self.too_old.package} was last made for Python {self.too_old.python})" if self.too_old else ""

    def _system_python(self, asked: bool, version: str) -> str:
        """The Python of the system, whose packages an environment made with it sees: "" when none is to be used."""
        if not (theirs := system_python.version()):
            if asked:
                raise ValueError(f"this computer has no Python of its own at {system_python.PYTHON}")
            return ""
        if not takes(self.folder, theirs):
            if asked:
                raise ValueError(f"the project's requires-python does not allow Python {theirs}, that of the system")
            return ""
        wanted = asked or (not version and sees_the_system(self.folder / FOLDER))
        return str(system_python.PYTHON) if wanted else ""

    def _too_old(self, finished: Finished, project: PythonProject) -> TooOld | None:
        """The package that could not be built, when PyPI has it ready to install for another Python only."""
        if (said := ready_made.made_only_for(map(strip_ansi, finished.lines))) is not None:
            name, version, python = said
            return TooOld(f"{name} {version}", python)
        found = ready_made.not_built(map(strip_ansi, finished.lines))
        if found is None or not of_pypi(self.root, self.folder, project, ["==".join(found)]):
            return None
        last = ready_made.last_python(*found)
        return TooOld(" ".join(found), last) if last and can_be_installed(last) else None

    def update(self) -> str:
        """Install what the project asks for now in the environment Candide made, as it was installed then; in another, what it
        lacks. ValueError says why not."""
        if not Trust().trusts(self.root):
            raise ValueError("installing a project runs its code: trust the folder first")
        if lacks := environment_of(self.root).lacking:
            project = self.project()
            if project is None or of_pypi(self.root, self.folder, project, lacks) != lacks:  # its files changed since it was asked
                raise ValueError("the project takes its packages from another index than PyPI: install them as it says")
            self.change(lambda python: [installation(python, *lacks, uv=uv_program())], "The dependencies are not installed")
            return _INSTALLED
        note, project = read_note(self.folder / FOLDER), self.project()
        if note is None or project is None:
            raise ValueError("Candide did not make this environment")
        include = [name for name in note.include if name in project.choices]
        system = self._system_python(False, "")
        if system and not is_of(version_of(python_of(self.folder / FOLDER)), system_python.version()):  # the system has another Python since: uv would make one that does not see it
            return self._made_again(include, note.itself)
        with self._alone():
            commands = [each for each in self.commands(include, itself=note.itself, keep=True, system=system) if not is_making(each)]
            finished = self._run(commands)
            if finished.exit_code == 0:
                self._note(include, note.itself)
        self.look()
        if finished.cancelled:
            raise ValueError("Stopped")
        if finished.exit_code != 0:
            self.too_old = self._too_old(finished, project)
            raise ValueError(f"The dependencies are not installed: {_reason(finished)}{self._why()}")
        return _INSTALLED

    def _made_again(self, include: list[str], itself: bool) -> str:
        said = self.create(include, install_project=itself)
        if not self.made:
            raise ValueError(said)
        return _INSTALLED

    def note_of(self, folder: pathlib.Path) -> Installed | None:
        """What Candide made this environment with, for this project; None for any other."""
        return read_note(folder) if folder == self.folder / FOLDER else None

    def choose(self, folder: str = "") -> str:
        """Use another Python environment for this project: its folder (python.environment lists those there are). None
        given, the one in the project's folder."""
        picked = pathlib.Path(folder).expanduser() if folder else None
        choose(self.root, self.root / picked if picked else None)
        self.look()
        now = environment_of(self.root)
        return f"Python {now.version} in {now.folder}" if now.python else "The project has no Python environment"

    def _note(self, include: list[str], itself: bool) -> None:
        if (project := self.project()) is not None:
            write_note(self.folder / FOLDER, Installed(needs_of(self.folder, project), tuple(include), itself))

    def _replace(self, commands: list[list[str]], more: dict[str, str]) -> tuple[Finished, bool]:
        """How it ended, and whether the environment is the one from before."""
        with Replacing(self.folder) as replacing:
            finished = self._run(commands, more)
            if finished.exit_code == 0:
                replacing.finished()
            return finished, replacing.set_aside

    @property
    def _most_at_once(self) -> int:
        return build_limit.files_at_once(self._core.settings.current.build_jobs)

    def install(self, *packages: str) -> None:
        """Add packages to the project's environment, never to the Python Candide runs on. ValueError says why not."""
        verb, asked = "is" if len(packages) == 1 else "are", [requirement(each) for each in packages]  # never an option, a path or an address
        self.change(lambda python: installations(python, self.project(), *asked, uv=uv_program()), f"{', '.join(packages)} {verb} not installed")

    def install_itself(self) -> None:
        """The project itself in its environment, editable. ValueError says why not."""
        project = self.project() or PythonProject()
        self.change(lambda python: installing_itself(python, project, uv=uv_program(), most=self._most_at_once, members=self.members()), "The project is not installed")

    def build_module(self) -> None:
        """The module the project writes in Rust, built into its environment. ValueError says why not."""
        self.change(lambda python: [maturin.building(python)], "The Rust module is not built")

    def change(self, commands_for: Callable[[pathlib.Path], list[list[str]]], failed: str, then: Callable[[], None] | None = None) -> None:
        """Runs what changes the packages of the project's environment. `then`: once it worked, before the project's
        files are looked at again. ValueError says why it did not."""
        if not Trust().trusts(self.root):
            raise ValueError("installing a package runs its code: trust the folder first")
        python = environment_of(self.root).python
        if python is None:
            raise ValueError("this project has no Python environment")
        folder = folder_of(python)
        with self._alone():
            finished = self._run(commands_for(python), {"UV_PROJECT_ENVIRONMENT": str(folder), "VIRTUAL_ENV": str(folder)}, python.parent)
            if finished.exit_code == 0:
                if then is not None:
                    then()
                if (note := self.note_of(folder)) is not None:  # the project's files changed with its packages
                    self._note(list(note.include), note.itself)
        self.look()
        if finished.cancelled:
            raise ValueError("Stopped")
        if finished.exit_code != 0:
            self.too_old = self._too_old(finished, self.project() or PythonProject())
            raise ValueError(f"{failed}: {_reason(finished)}{self._why()}")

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

    def _run(self, commands: list[list[str]], more: dict[str, str] | None = None, programs: pathlib.Path | None = None) -> Finished:
        """`programs`: of the environment, first on the PATH: a project may be built with the Meson that is in there."""
        if not commands:
            return Finished(0, False, 0.0, ())
        # One that is active around Candide, or named by the user's shell, is not this project's.
        env = {"VIRTUAL_ENV": "", "UV_PROJECT_ENVIRONMENT": "", "PYTHONPATH": "", **build_limit.environment(self._most_at_once), **(more or {})}
        env["PATH"] = os.pathsep.join([str(programs or python_of(self.folder / FOLDER).parent), os.environ.get("PATH", "")])
        self.lacks, self.too_old, self.to_fetch, self.newer_uv = None, None, "", ""
        for argv in commands:
            finished = self._run_one(argv, env)
            if finished.exit_code != 0 and argv[1:4] == ["pip", "install", "--python"]:
                finished = self._as_old_packages_need(argv, env, finished)
            if finished.exit_code != 0:
                self.lacks = None if finished.cancelled else _lacks(finished)
                self.to_fetch = "" if finished.cancelled else ready_made.python_to_fetch(map(strip_ansi, finished.lines))
                self.newer_uv = ready_made.newer_uv(map(strip_ansi, finished.lines))
                break
        return finished

    def _run_one(self, argv: list[str], env: dict[str, str], before: tuple[str, ...] = ()) -> Finished:
        """What it compiles is told while it does."""
        watch = CompiledWatch(version_of(python_of(self.folder / FOLDER)), self._ready_for, self._compiles)
        try:
            return self._jobs.run(_KEY, argv, self.folder, cancellable=True, env=env, read=watch.read, before=before, wanted=self._goes_on)
        finally:
            watch.close()
            self.compiled = None

    def _goes_on(self) -> bool:
        return not self._cancelled and not self._stopped

    def _as_old_packages_need(self, argv: list[str], env: dict[str, str], finished: Finished) -> Finished:
        """Once more, with what a setup.py uses and does not ask for already in the environment, where it is then built.
        https://docs.astral.sh/uv/concepts/projects/config/#build-isolation"""
        there: list[str] = []
        while finished.exit_code != 0 and self._goes_on() and len(there) < _MOST_LACKED:
            lacked = old_builds.lacked_while_built(finished.lines)
            if lacked == old_builds.OF_SETUPTOOLS and not there:
                there.append(lacked)
                finished = self._with_older_setuptools(argv, env)
                continue
            project = self.project() or PythonProject()
            if lacked is None or lacked in there or not of_pypi(self.root, self.folder, project, [lacked]):
                break
            there.append(lacked)
            asked = next((need for need in wanted_as(self.root, project, lacked) if "@" not in need), lacked)
            brought = self._run_one([*argv[:5], old_builds.SETUPTOOLS, "wheel", asked], env, (f"A package is built with {lacked}, and does not say so: put in first",))
            if brought.exit_code != 0:
                break
            finished = self._run_one(argv, {**env, "UV_NO_BUILD_ISOLATION": "1"})
        return finished

    def _with_older_setuptools(self, argv: list[str], env: dict[str, str]) -> Finished:
        """Once more. https://docs.astral.sh/uv/reference/environment/#uv_build_constraint"""
        with tempfile.TemporaryDirectory(prefix="candide-") as folder:
            constraint = pathlib.Path(folder, "build.txt")
            constraint.write_text(f"{old_builds.SETUPTOOLS}\n", encoding="utf-8")
            why = f"An old package is built with pkg_resources, which setuptools no longer has: once more with {old_builds.SETUPTOOLS}"
            return self._run_one(argv, {**env, "UV_BUILD_CONSTRAINT": str(constraint)}, (why,))

    def _ready_for(self, name: str, version: str) -> str:
        python = ready_made.last_python(name, version) if of_pypi(self.root, self.folder, self.project() or PythonProject(), [f"{name}=={version}"]) else ""
        return python if python and can_be_installed(python) else ""

    def _compiles(self, compiled: Compiled) -> None:
        self.compiled = compiled
        self._tell()

    def observe(self, changed: Callable[[], None]) -> Callable[[], None]:
        self._observers.append(changed)
        return lambda: self._observers.remove(changed)

    def look(self) -> None:
        """Any thread: `current` is what the project's folder has now."""
        with self._looking:
            self._look_at_environment()

    def _watch(self) -> None:
        while not self._stopped:
            self._wake.wait(_SECONDS)
            self._wake.clear()
            try:
                if not self._stopped and not self.making:  # half made, it has no packages yet
                    self._look()
            except Exception:
                _LOGGER.exception("looking for the project's Python environment failed")

    def _packages_at(self) -> tuple[str, float]:
        python = self.current.python
        return (str(python), installed_at(folder_of(python))) if python else ("", 0.0)

    def _look(self) -> None:
        self.look()
        seen, self._packages_seen = self._packages_seen, self._packages_at()
        if self._packages_seen[0] != self._packages_served[0]:
            self._packages_served = self._packages_seen  # another environment: its server is a new one already
        elif self._packages_seen != self._packages_served and seen == self._packages_seen:  # and no more come, in a terminal say
            self._packages_served = self._packages_seen
            self._restart_server()

    def _restart_server(self) -> None:
        """It does not look again for the packages it did not find."""
        provider = self._core.code_model.provider_of("python")
        if isinstance(provider, LspLanguage):
            self._core.post(provider.restart)

    def _look_at_environment(self) -> None:
        now = environment_of(self.root)
        if now == self.current:
            return
        same = {"outdated": False, "changed_at": 0.0, "lacking": (), "is_project": False}
        other = now._replace(**same) != self.current._replace(**same)
        self.current = now
        if other:
            self._restart_server()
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
    plugin.packages = PythonPackages(core, plugin)
    core.python_envs = plugin
    return plugin.stop
