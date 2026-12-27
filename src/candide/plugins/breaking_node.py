"""Trying the commits of a history with the test of a Node project: the command that its own framework runs for that one
test, in a copy of the repository whose `node_modules` are links to the user's, the folders of the project's own packages
being those of the copy."""

from __future__ import annotations

import os
import pathlib
from collections.abc import Callable, Sequence

from candide.core.ansi import OWN_COLOURS, strip_ansi
from candide.plugins import node_tests
from candide.plugins.breaking_pytest import LONGEST_RUN
from candide.plugins.build_model import PASSED, Target
from candide.plugins.git import Git

Run = Callable[[list[str], pathlib.Path, dict[str, str], float], tuple[int, list[str]]]

PACKAGES = "node_modules"
REPORT = "node-report.json"  # what a run of the test leaves, in the folder of the search
_KEPT = (".bin", ".pnpm")  # the entries that begin with "." and are lent all the same
_FAILED = ("FAIL", "TIMEOUT", "UNEXPECTEDPASS")  # a test that ran and did not pass
_WHY = ("Error", "SyntaxError", "ReferenceError", "TypeError")
_NO_MODULE = "Cannot find module"
_APART = (".git", ".hg", ".svn")  # a copy of the repository has none of these
_MOST_WORD = 300  # letters of what the framework said, in a sentence
_LEAD_TO_CODE = ("NODE_PATH", "NODE_OPTIONS")  # variables of the user that may name files of the project
_NO_LINKS = "The packages of the project cannot be linked into a copy of the repository"


def lend_packages(user_root: pathlib.Path, copy_root: pathlib.Path, folders: Sequence[str]) -> bool:
    """A `node_modules` in `copy_root` for each of the `folders` the user has one in: of links to the user's entries, so that
    the copy runs with the packages installed today. A link that a workspace makes to a folder of the project itself leads
    into the copy, so that a commit runs with its own code. False when this system refuses to make links."""
    for folder in folders:
        theirs, ours = user_root / folder / PACKAGES, copy_root / folder / PACKAGES
        if not theirs.is_dir() or ours.exists() or ours.is_symlink():
            continue  # nothing to lend there, or the commit has a node_modules of its own in that place
        if not _lent(theirs, ours, user_root, copy_root):
            return False
    return True


def _lent(theirs: pathlib.Path, ours: pathlib.Path, user_root: pathlib.Path, copy_root: pathlib.Path) -> bool:
    """`ours`, filled with a link to each entry of `theirs`; a scope's folder gets one per entry of its own. False when a
    link cannot be made."""
    try:
        ours.mkdir(parents=True)
        entries = list(theirs.iterdir())
    except OSError:
        return False
    for entry in entries:
        if entry.name.startswith(".") and entry.name not in _KEPT:
            continue  # .cache, .vite and the like: a run writes in the user's own folder
        if not entry.exists():
            continue  # a link that leads nowhere, or to itself
        if entry.is_dir() and entry.name.startswith("@"):
            if not _lent(entry, ours / entry.name, user_root, copy_root):
                return False
            continue
        try:
            (ours / entry.name).symlink_to(_aimed(entry, user_root, copy_root), target_is_directory=entry.is_dir())
        except OSError:  # Windows, without the right to make links
            return False
    return True


def _aimed(entry: pathlib.Path, user_root: pathlib.Path, copy_root: pathlib.Path) -> pathlib.Path:
    """What `entry` is to be a link to: the same folder in the copy when it links to one of the project's own, as npm, yarn
    and pnpm do for a workspace's packages, else what it resolves to."""
    real, root = entry.resolve(), user_root.resolve()
    inside = real.relative_to(root) if real.is_relative_to(root) else None
    return copy_root / inside if entry.is_symlink() and inside is not None and PACKAGES not in inside.parts else real


def folders_with_packages(root: pathlib.Path) -> list[str]:
    """The folders of the project that have a `node_modules` of their own: its own, and each package's."""
    found = []
    for here, folders, _files in os.walk(root):
        if PACKAGES in folders:
            found.append(pathlib.Path(here).relative_to(root).as_posix())
            folders.remove(PACKAGES)
        folders[:] = [name for name in folders if name not in _APART]
    return ["" if folder == "." else folder for folder in found]


def folders_that_lend(top: pathlib.Path, root: pathlib.Path) -> list[str]:
    """Those of the project at `root`, and of the folders above it up to `top`, that of its repository: node looks there too."""
    inside = root.relative_to(top)
    above = [folder.as_posix() for folder in inside.parents if (top / folder / PACKAGES).is_dir()] if inside.parts else []
    return [*above, *((inside / folder).as_posix() for folder in folders_with_packages(root))]


def answer_of(
    text: str, name: str, root: pathlib.Path, folder: pathlib.Path, *, events: bool = False, written: Sequence[node_tests.Written] = ()
) -> bool | None:
    """Whether the test `name` passed at that commit, failed, or the report does not tell. `root`: the project's folder in
    the copy, which the paths of the report are read from; `folder`: where the framework ran; `events`: what `node --test`
    wrote, a line for each test, else what jest's or vitest's JSON reporter left; `written`: the tests that commit has in the file, which
    a table's cases are named after."""
    if not text.strip():
        return None  # no report: it did not run
    try:
        ran = node_tests.of_events(text.splitlines(), root, folder) if events else node_tests.of_report(text, root)
    except (ValueError, KeyError):  # a report cut short: the run was stopped
        return None
    told = [result.result for result, _test in node_tests.results_of(ran, written) if result.name == name or result.name.startswith(f"{name}::")]
    if any(answer in _FAILED for answer in told):
        return False
    return True if told and all(answer in PASSED for answer in told) else None


class NodeTrier:
    """The test of one package, run alone by its framework in the copy of the project: what it imports is the commit's,
    because the packages a workspace links lead into the copy."""

    source = ""  # the project's own folder: each test runs in the folder of its package

    def __init__(self, core, system: str, name: str, run: Run):
        self._core, self._system, self._name, self._run = core, system, name, run
        self._root = core.workspace.root
        self._prefix = Git(self._root).prefix()  # where the project sits in its repository
        self._top = self._root.parents[len(pathlib.PurePosixPath(self._prefix).parts) - 1] if self._prefix else self._root
        self._env = {kind: value for kind, value in {**core.build_environments[system](), **OWN_COLOURS}.items() if value is not None}
        self._target = self._command(REPORT)  # a package whose tests Candide cannot name one by one refuses here, before any commit
        self._inside = pathlib.Path(self._target.folder).relative_to(self._root).as_posix()
        self._inside = "" if self._inside == "." else self._inside  # the project's own folder

    def refusal(self, copy: pathlib.Path) -> str:
        """Why no commit can be tried, "" when they all can."""
        return "" if lend_packages(self._top, copy, folders_that_lend(self._top, self._root)) else _NO_LINKS

    def try_commit(self, _commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        """Whether the test passes in `where`, the copy of the project, and what the framework printed."""
        at = where / self._inside if self._inside else where
        if not at.is_dir():
            return None, []  # a commit that has no such package there tells nothing
        report = folder / REPORT
        report.unlink(missing_ok=True)
        target = self._command(str(report))
        _code, lines = self._run(self._in_copy(target, where), at, self._environment(target, where), LONGEST_RUN)
        said = [strip_ansi(line) for line in lines]
        return self._answer(report, where, at, target), said

    @staticmethod
    def why(lines: Sequence[str]) -> str:
        """The first line that says what could not be read, cut to 300 letters."""
        said = map(str.strip, lines)
        return next((line for line in said if line.startswith(_WHY) or _NO_MODULE in line), "")[:_MOST_WORD]

    def _command(self, report: str) -> Target:
        """What runs the test alone and leaves its report in `report`, as the project's own plugin runs it for the user."""
        return self._core.commands.run(f"{self._system}.test_reported", name=self._name, report=report)

    def _in_copy(self, target: Target, where: pathlib.Path) -> list[str]:
        """Its command, which leads nowhere in the user's folder: the framework's program, and what the script names."""
        return [self._moved(word, where) for word in target.command]

    def _moved(self, text: str, where: pathlib.Path) -> str:
        """With each path of the user's folder in `where`: `--config=/home/me/project/jest.config.js` too."""
        return str(where) if text == str(self._root) else text.replace(f"{self._root}{os.sep}", f"{where}{os.sep}")

    def _environment(self, target: Target, where: pathlib.Path) -> dict[str, str]:
        """What the run gets: the project's own, and `CI`, so that no framework waits for the keyboard."""
        users = {name: os.environ[name] for name in _LEAD_TO_CODE if name in os.environ}
        given = {**users, **self._env, **dict(target.environment)}
        return {**{name: self._moved(value, where) for name, value in given.items()}, "CI": "1"}

    def _answer(self, report: pathlib.Path, where: pathlib.Path, at: pathlib.Path, target: Target) -> bool | None:
        events = report.as_posix() in dict(target.environment).get("NODE_OPTIONS", "")  # node --test is told there, jest and vitest by a flag
        path = self._name.partition("::")[0]
        written = node_tests.tests_of(path, self._core.runner.read_text(where / path) or "")
        return answer_of(self._core.runner.read_text(report) or "", self._name, where, at, events=events, written=written)
