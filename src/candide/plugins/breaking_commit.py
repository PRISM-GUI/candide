"""The commit that broke a test: it is run, as it is written now, on each commit of a copy of the repository made elsewhere."""

from __future__ import annotations

import os
import pathlib
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable, Sequence

from candide.core.breaking_commit import Commit, Found, search
from candide.core.core import Core
from candide.core.files import is_own_file
from candide.core.python_folder import python_folder
from candide.core.runner import RunHandle
from candide.core.trust import Trust
from candide.core.workspace import project_python
from candide.plugins.git import Git
from candide.plugins.pytest_tests import CHANNEL, configured_below, refuse_option
from candide.plugins.run import environment_of

_COUNTS = re.compile(r"^[= ]*(\d+ \w+(?:, \d+ \w+)*) in [\d.]+s\b")  # pytest's last words: "1 failed, 2 passed in 0.12s"
_LOG = ("git", "log", "--first-parent", "-n", "1000", "--date=short", "--format=%H%x00%ad%x00%s")
_FINDER = "import sys; print(any('editable' in type(f).__module__ for f in sys.meta_path[:1]))"
# Runs pytest with the copy in place of the folder it was made from, where an editable install says the sources are: a module that an
# older commit does not have must be missing there, not today's.
_START = """
import os, runpy, sys
root, copy = sys.argv[1:3]
del sys.argv[1:3]
prefix = os.path.realpath(sys.prefix) + os.sep
def moved(path):
    real = os.path.realpath(path)
    inside = (real + os.sep).startswith(root + os.sep) and not (real + os.sep).startswith(prefix)
    return copy + real[len(root):] if inside else path
sys.path[:] = [moved(path) for path in sys.path]
for finder in sys.meta_path:
    places = getattr(sys.modules.get(getattr(finder, "__module__", None)), "MAPPING", None)
    if isinstance(places, dict):
        places.update({name: moved(place) for name, place in places.items()})
runpy.run_module("pytest", run_name="__main__", alter_sys=True)
"""
_NO_HISTORY = "There is no history to look in"
_NO_TRUST = "Trying older commits runs their code: trust the folder first"
_MESON_PYTHON = "This project is installed by meson-python, which always runs the sources of this folder: an older commit cannot be tried"
_STOPPED = "Stopped"
_BUSY = "It looks for the commit that broke another test: stop that first"
_ANSWERS = {True: "passes", False: "fails", None: "does not tell"}
_LONG = 600.0  # seconds a copy or a checkout may take
_LONGEST_RUN = 600.0  # and the test
_MOST_WORD = 300  # letters of what pytest said, in a sentence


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
        """Which commit broke the pytest test `name` (`file.py::test`, or a file): it is run on the commits before, in a
        copy of the repository, so that neither the user's files nor `.git` are touched."""
        if not Trust().trusts(self._root):
            return _NO_TRUST
        refuse_option(name)
        path = name.partition("::")[0]
        if not is_own_file(self._root, path) or not (self._root / path).is_file():
            return f"{name} is no test of the project"
        if not self._one.acquire(blocking=False):
            return _BUSY
        try:
            self._stopped.clear()
            return self._found_in(name, path)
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

    def _found_in(self, name: str, path: str) -> str:
        commits = self._commits()
        if not commits:
            return _NO_HISTORY
        output = self._core.output
        run, said = output.start(f"Looking for the commit that broke {name}", CHANNEL, self._root), _STOPPED
        try:
            said = self._told(name, path, commits, lambda line: output.write(run, [line]))
        finally:
            output.finish(run, said)
        return said

    def _told(self, name: str, path: str, commits: Sequence[Commit], say: Callable[[str], None]) -> str:
        with tempfile.TemporaryDirectory(prefix="candide-commits-", ignore_cleanup_errors=True) as folder:
            try:
                found = self._search(name, path, commits, pathlib.Path(folder).resolve(), say)
            except Stopped:
                return _STOPPED
        self._keep(name, found)
        return found.said

    def _commits(self) -> list[Commit]:
        """The commits of the branch checked out, newest first, the first parents only; none without a repository."""
        code, out, _err = self._git._run(list(_LOG), _LONG)
        if code != 0:
            return []
        commits = []
        for line in out.splitlines():
            sha, _, rest = line.partition("\0")
            date, _, subject = rest.partition("\0")
            if sha:
                commits.append(Commit(sha, date, subject))
        return commits

    def _search(self, name: str, path: str, commits: Sequence[Commit], folder: pathlib.Path, say: Callable[[str], None]) -> Found:
        copy = folder / "copy"
        if not self._copied(copy):
            return Found((), None, 0, "The repository could not be copied")
        if self._meson_python(copy):
            return Found((), None, 0, _MESON_PYTHON)
        in_copy, where = Git(copy), copy / self._git.prefix()
        told: dict[str, tuple[bool | None, list[str]]] = {}

        def passes(commit: Commit) -> bool | None:
            answer, _lines = told[commit.sha] = self._try(in_copy, commit, copy, where, path, name)
            say(f"{commit.sha[:8]} of {commit.date} {_ANSWERS[answer]}: {commit.subject}")
            return answer

        found = search(commits, passes)
        return found._replace(said=_with_why(told.get(commits[0].sha), found.said))

    def _copied(self, copy: pathlib.Path) -> bool:
        """A copy of the repository, which borrows its objects, checks nothing out and brings no hook of the user's."""
        top = self._git._run(["git", "rev-parse", "--show-toplevel"])[1].strip() or str(self._root)
        return self._git._run(["git", "clone", "-q", "--shared", "--no-checkout", "--template=", top, str(copy)], _LONG)[0] == 0

    def _meson_python(self, copy: pathlib.Path) -> bool:
        """Whether a finder of the installed project runs the sources of the user's folder whatever PYTHONPATH says."""
        return any(line.strip() == "True" for line in self._run([str(project_python(self._root)), "-c", _FINDER], copy, {})[1])

    def _try(
        self, in_copy: Git, commit: Commit, copy: pathlib.Path, where: pathlib.Path, path: str, name: str
    ) -> tuple[bool | None, list[str]]:
        """Whether the test passes at `commit`, in `where`, the copy of the project there; and what pytest printed."""
        if in_copy._run(["git", "checkout", "-q", "--force", "--detach", commit.sha], _LONG)[0] != 0:
            return None, []  # a commit that cannot be checked out tells nothing
        if not is_own_file(copy, (where / path).relative_to(copy).as_posix()):
            return None, []  # a link of that commit would lead the test's text out of the copy
        try:
            text = (self._root / path).read_bytes()
            (where / path).parent.mkdir(parents=True, exist_ok=True)
            (where / path).write_bytes(text)
        except OSError:
            return None, []
        code, lines = self._run(_argv(self._root, where, name), where, _env(self._root, copy, where))
        return _answer(code, lines), lines

    def _run(self, argv: list[str], cwd: pathlib.Path, env: dict[str, str]) -> tuple[int, list[str]]:
        """Beside what the user runs, which goes on. One that does not end tells nothing."""
        if self._stopped.is_set():
            raise Stopped
        lines: list[str] = []
        handle = self._running = self._core.runner.run(argv, cwd, lines.append, env)
        if self._stopped.is_set():  # pressed while it was started
            handle.cancel()
        try:
            code = handle.wait(_LONGEST_RUN)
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


def _argv(root: pathlib.Path, where: pathlib.Path, name: str) -> list[str]:
    """What runs the test alone, with the settings pytest has when the user runs it, those of that commit."""
    settings = configured_below(root, where)
    return [str(project_python(root)), "-c", _START, str(root.resolve()), str(where), "-p", "no:cacheprovider", "-q", "--color=no", "--rootdir=.", *settings, name]


def _env(root: pathlib.Path, copy: pathlib.Path, where: pathlib.Path) -> dict[str, str]:
    """The environment of the user's folder, with the copy's sources first."""
    project = where / python_folder(root).relative_to(root)
    folders = dict.fromkeys(place for each in (project, where, copy) for place in (each / "src", each))
    paths = [str(folder) for folder in folders if folder.is_dir()]
    return {**environment_of(root), "PYTHONPATH": os.pathsep.join(paths), "PYTHONDONTWRITEBYTECODE": "1"}


def _answer(exit_code: int, lines: Sequence[str]) -> bool | None:
    """What pytest said of one commit: True when the test passed, False when it failed, None when it tells nothing. Not by the exit code
    alone: 1 is also a fixture the commit does not have, or a coverage too low."""
    if exit_code not in (0, 1):
        return None
    counted = next((found[1] for line in reversed(lines) if (found := _COUNTS.match(line))), "")
    if "failed" in counted:
        return False
    return True if "passed" in counted and "error" not in counted else None


def _with_why(head: tuple[bool | None, list[str]] | None, said: str) -> str:
    """`said`, and why the last commit could not run the test."""
    if head is None or head[0] is not None:
        return said
    why = _last_word(head[1])
    return f"{said}: {why}" if why else said


def _last_word(lines: Sequence[str]) -> str:
    """The last line of pytest's that begins with "E " or "ERROR", cut to 300 letters."""
    said = [line.strip() for line in lines]
    words = [line for line in said if line.startswith(("E ", "ERROR"))]
    return words[-1][:_MOST_WORD] if words else ""


def activate(core: Core) -> None:
    core.breaking = BreakingCommitPlugin(core)
