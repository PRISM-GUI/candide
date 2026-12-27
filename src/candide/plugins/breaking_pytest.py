"""Trying the commits of a history with pytest's test, as it is written now, in the copy of the repository."""

from __future__ import annotations

import os
import pathlib
import re
from collections.abc import Callable, Mapping, Sequence

from candide.core.files import is_own_file
from candide.core.python_folder import python_folder
from candide.core.workspace import project_python
from candide.plugins.pytest_tests import configured_below
from candide.plugins.run import environment_of

Run = Callable[[list[str], pathlib.Path, dict[str, str], float], tuple[int, list[str]]]

_COUNTS = re.compile(r"^[= ]*(\d+ \w+(?:, \d+ \w+)*) in [\d.]+s\b")  # pytest's last words: "1 failed, 2 passed in 0.12s"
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
MESON_PYTHON = "This project is installed by meson-python, which always runs the sources of this folder: an older commit cannot be tried"
LONGEST_RUN = 600.0  # seconds a run of the test may take
_MOST_WORD = 300  # letters of what pytest said, in a sentence


class PytestTrier:
    """The test as it is written now, put in the copy: what it imports is the commit's, not this folder's."""

    source = ""  # pytest's names are the project's own, whatever it builds

    def __init__(self, root: pathlib.Path, path: str, name: str, run: Run, settings: Mapping[str, str] | None = None):
        """`settings`: the variables that the project's pytest needs besides."""
        self._root, self._path, self._name, self._run, self._settings = root, path, name, run, dict(settings or {})

    def refusal(self, copy: pathlib.Path) -> str:
        """Why no commit can be tried, "" when they all can."""
        found = self._run([str(project_python(self._root)), "-c", _FINDER], copy, {}, LONGEST_RUN)[1]
        return MESON_PYTHON if any(line.strip() == "True" for line in found) else ""

    def try_commit(self, _commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        """Whether the test passes in `where`, the copy of the project, and what it printed."""
        copy = folder / "copy"
        if not is_own_file(copy, (where / self._path).relative_to(copy).as_posix()):
            return None, []  # a link of that commit would lead the test's text out of the copy
        try:
            text = (self._root / self._path).read_bytes()
            (where / self._path).parent.mkdir(parents=True, exist_ok=True)
            (where / self._path).write_bytes(text)
        except OSError:
            return None, []
        code, lines = self._run(_argv(self._root, where, self._name), where, {**_env(self._root, copy, where), **self._settings}, LONGEST_RUN)
        return _answer(code, lines), lines

    def why(self, lines: Sequence[str]) -> str:
        """The last line of pytest's that begins with "E " or "ERROR", cut to 300 letters."""
        said = [line.strip() for line in lines]
        words = [line for line in said if line.startswith(("E ", "ERROR"))]
        return words[-1][:_MOST_WORD] if words else ""


def _argv(root: pathlib.Path, where: pathlib.Path, name: str) -> list[str]:
    """What runs the test alone, with the settings pytest has when the user runs it, those of that commit."""
    settings = configured_below(root, where)
    return [
        str(project_python(root)),
        "-c",
        _START,
        str(root.resolve()),
        str(where),
        "-p",
        "no:cacheprovider",
        "-q",
        "--color=no",
        "--rootdir=.",
        *settings,
        name,
    ]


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
