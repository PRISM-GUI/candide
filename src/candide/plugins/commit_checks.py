"""The project's files checked by pre-commit, as the hook of a commit does it: what it finds is in the Problems, at its place.
Offered to a project that has a configuration, so that a copy where `pre-commit install` was not run says nothing less."""

from __future__ import annotations

import functools
import pathlib
import subprocess

from candide.core import commit_checks, programs, tools
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.files import is_own_file
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.core.workspace import names_a_project_file, project_python
from candide.plugins.git import Git
from candide.plugins.run import Program

SOURCE = "commit checks"
NAME = "pre-commit"
HOOK = "hooks/pre-commit"  # what git runs before a commit, in the repository's own folder
_MOST_FILES = 200  # a longer list is read as every file of the project
_SECONDS = 30.0  # for writing the hook, which needs no network
_TRUST = "The checks run programs the project names: trust the folder first"
_NO_FILE = "No file to check"


class CommitChecksPlugin:
    """Held by the core, `core`: its commit_checks commands."""

    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._when: dict[str, int] = {}  # of each file with a problem, its time when the problem was found
        self.stop = core.workspace.observe(self._files_changed)
        core.commands.command("commit_checks.run", mutating=True)(self.run)
        core.commands.command("commit_checks.turn_on", mutating=True)(self.turn_on)

    @property
    def is_wanted(self) -> bool:
        """The project's repository has a configuration at its top, and no hook of pre-commit checks its commits here."""
        return Trust().trusts(self._root) and self._has_config() and self._at_the_top() and not self._hook_installed()

    def run(self, files: list[str] | None = None) -> str:
        """Check the files of the project with pre-commit, as a commit would: `files`, those changed since the last commit, or
        every file of the project when they are none, or too many. What it finds goes to the Problems, at its place; the
        sentence is for the status bar."""
        if not Trust().trusts(self._root):
            return _TRUST
        checked = None if files is None else self._own_files(files)
        if checked is not None:
            if not checked:
                return _NO_FILE
            if len(checked) > _MOST_FILES:
                checked = None
        finished = self._core.programs.beside(Program(self._asked(checked), self._root, {}), NAME)
        return "Stopped" if finished.cancelled else self._told("\n".join(finished.lines))

    def turn_on(self) -> str:
        """Write the hook that runs pre-commit before each commit, in this copy of the repository, so that a commit that its
        configuration refuses does not go through."""
        if not Trust().trusts(self._root):
            return _TRUST
        lines: list[str] = []
        try:
            code = self._core.programs.watched(Program([self._program(), "install"], self._root, {}), lines.append, _SECONDS)
        except subprocess.TimeoutExpired:
            return "pre-commit install did not end in 30 seconds"
        if code == 0:
            return "Each commit is checked from now on"
        if code is None:
            return "Stopped"
        return commit_checks.summary([], "\n".join(lines)) or "pre-commit could not write the hook"

    def told(self, output: str) -> str:
        """What a commit that a hook refused said: its problems go to the Problems, at their place, and the sentence is for the
        status bar."""
        return self._told(output)

    def cleared(self) -> None:
        """A commit went through: the problems of the one a hook refused before it are gone."""
        self._publish([])

    # What it reads and says

    def _told(self, output: str) -> str:
        hooks = commit_checks.hooks_of(output)
        self._publish(hooks or [commit_checks.another(output)])
        return commit_checks.summary(hooks, output)

    def _publish(self, hooks: list[commit_checks.Hook]) -> None:
        """The problems of the failed hooks, by file, for the Problems panel."""
        by_path: dict[str, list[Fact]] = {}
        for problem in commit_checks.problems_of(hooks):
            if (path := self._here(problem.path)) is None:
                continue
            at = Position(problem.line, problem.column)
            by_path.setdefault(path, []).append(
                Fact(
                    "diagnostic",
                    Location(path, Range(at, at)),
                    SOURCE,
                    None,
                    problem.message,
                    data={"severity": "error", "notes": [], "column": problem.column},
                )
            )
        self._when = {path: self._time_of(path) for path in by_path}
        self._core.facts.replace_source(SOURCE, by_path)

    @functools.cached_property
    def _prefix(self) -> str:
        """The project's folder in its repository, "" for its top: the hooks run there."""
        return Git(self._root).prefix()

    def _here(self, path: str) -> str | None:
        """The project's name of a file a hook names, from the top of the repository or whole; None for one it does not have."""
        whole = pathlib.Path(path)
        said = whole.relative_to(self._root).as_posix() if whole.is_absolute() and whole.is_relative_to(self._root) else path.removeprefix(self._prefix)
        return said if names_a_project_file(said) and is_own_file(self._root, said) and (self._root / said).is_file() else None

    def _files_changed(self, paths: set[str]) -> None:
        """What was found in a file is not true of it any more once it was saved, or another branch has another one."""
        for path in paths & self._when.keys():
            if self._time_of(path) != self._when[path]:  # the hooks' own changes are told after what they found
                del self._when[path]
                self._core.facts.replace(SOURCE, path, [])

    def _time_of(self, path: str) -> int:
        try:
            return (self._root / path).stat().st_mtime_ns
        except OSError:
            return 0

    def _asked(self, checked: list[str] | None) -> list[str]:
        asking = ["--all-files"] if checked is None else ["--files", *checked]
        return [self._program(), "run", "--color", "never", *asking]

    def _own_files(self, files: list[str]) -> list[str]:
        """Those of `files` that the project has, each once, in the order they came."""
        kept = (path for path in dict.fromkeys(files) if names_a_project_file(path) and is_own_file(self._root, path))
        return [path for path in kept if (self._root / path).is_file()]

    # What it needs

    def _has_config(self) -> bool:
        return is_own_file(self._root, commit_checks.CONFIG) and (self._root / commit_checks.CONFIG).is_file()

    def _at_the_top(self) -> bool:
        """pre-commit reads the configuration from the top of the repository, and the hook runs there."""
        code, out, _ = Git(self._root)._run(["git", "rev-parse", "--show-toplevel"])
        return code == 0 and pathlib.Path(out.strip()).resolve() == self._root

    def _hook_installed(self) -> bool:
        """Whether a hook runs before a commit here: pre-commit's own, or one somebody else wrote, which is not overwritten. Also when
        the user keeps the hooks elsewhere: pre-commit refuses to write there."""
        if Git(self._root)._run(["git", "config", "--get", "core.hooksPath"])[0] == 0:
            return True
        code, out, _ = Git(self._root)._run(["git", "rev-parse", "--git-path", HOOK])
        if code != 0 or not out.strip():
            return False
        hook = pathlib.Path(out.strip())
        return (hook if hook.is_absolute() else self._root / hook).exists()

    def _program(self) -> str:
        """The project's own, else one the user has, else Candide's, installed for it when it is not there yet."""
        found = project_program(self._root) or programs.find(NAME, outside=[self._root])
        if found is None:
            if not tools.has(NAME):
                tools.install(NAME)
            found = str(tools.executable(NAME))
        return found


def project_program(root: pathlib.Path) -> str | None:
    """pre-commit as the project's Python environment has it, beside its Python; None when it has none."""
    folder = project_python(root).parent
    return next((str(folder / name) for name in (NAME, f"{NAME}.exe") if (folder / name).is_file()), None)


def activate(core: Core):
    core.commit_checks = plugin = CommitChecksPlugin(core)
    return plugin.stop
