"""MicroPython: the project's files run on the board that is plugged in, and are copied to it. The board is shown when one of the
project's own files imports a module only a board has."""

from __future__ import annotations

import json
import pathlib
import tempfile
from collections.abc import Callable

from candide.core import setup, tools
from candide.core.board import Board as ProjectsBoard
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.files import is_own_file, project_text
from candide.core.micropython import USB, for_a_board, goes_on_a_board, is_beside_the_program, made_for_a_board, starts_a_board, to_copy
from candide.core.serial_port import the_port
from candide.core.workspace import is_vendored
from candide.plugins.build_plugin import result_of
from candide.plugins.mcu import serial_rights
from candide.plugins.meson_jobs import Finished, Jobs, RunResult
from candide.plugins.run import Program, exit_line

TITLE = "MicroPython"
_CHANNEL = "micropython"  # the name the jobs of a copy run under
_PROGRAM = pathlib.Path(__file__).parent.parent / "micropython_board.py"  # run by the Python that has mpremote
_MPREMOTE = "mpremote>=1.24,<2"
_NONE = "MicroPython boards are reached with mpremote: File > Set Up Tools installs it"
_NO_FILE = "No file of this project goes on a board"
_FIRST_BYTES = 8 << 10  # of a file, when the project is looked at
_READ_FIRST = 300  # files of the project at activation, those nearest the top first
_MOST_FILES = 500
_MOST_BYTES = 4 << 20
_OTHERS = ("platformio.ini", "idf_component.yml")  # what another plugin builds for a board of its own
_BUILDS = ("CMakeLists.txt", "Makefile", "Cargo.toml", "meson.build")


def activate(core: Core) -> Callable[[], None]:
    """Always made: a project may get its first file for a board later."""
    return MicroPythonPlugin(core).stop


class MicroPythonPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._jobs = Jobs(core.runner, core.output)
        self._texts: dict[str, str | None] = {}  # the first bytes of the files looked at, None for one that is not there
        self._for: set[str] = set()  # the project's files that say a board
        self._shown = False
        self._unwatch: Callable[[], None] = lambda: None
        if self._another_builds_it():
            return
        core.commands.command("micropython.load", always_asks=True)(self.load)
        core.commands.command("micropython.cancel")(self.cancel)
        core.commands.command("micropython.install", mutating=True)(self.install)
        core.tool_checks.append(self._tool_checks)
        self._look()
        self._unwatch = core.workspace.observe(self._files_changed)

    def stop(self) -> None:
        """Gives back what it lent the project: the observer, the maker, the board and the tool check."""
        self._unwatch()
        self._give_back()
        if self._shown:
            self._core.board.show(None)
            self._shown = False
        self._jobs.cancel_all()
        if self._tool_checks in self._core.tool_checks:
            self._core.tool_checks.remove(self._tool_checks)

    # Whether the project is for a board

    def _another_builds_it(self) -> bool:
        """Whether another plugin has this project's board, or builds it for one."""
        return self._core.board.now is not None or any((self._root / other).is_file() for other in _OTHERS) or any(self._root.glob("*.ino"))

    def _first_files(self) -> list[str]:
        """The project's own Python files, a board's first ones before the others, those nearest the top first."""
        files = (path for path in self._core.workspace.files() if path.endswith(".py") and not is_vendored(path))
        return sorted(files, key=lambda path: (not starts_a_board(path), path.count("/"), path))[:_READ_FIRST]

    def _look(self) -> None:
        files, read = self._first_files(), self._reader(self._texts)
        self._for = {path for path in files if for_a_board(read, path)}
        self._say_board([path for path in files if not is_beside_the_program(path)])

    def _is_for_a_board(self, program: list[str]) -> bool:
        """`program`: the files looked at, without the tests and the examples, which say nothing of the others."""
        built = any((self._root / name).is_file() for name in _BUILDS)
        return made_for_a_board(self._for.intersection(program), len(program), built=built)

    def _reader(self, known: dict[str, str | None]) -> Callable[[str], str | None]:
        """What `for_a_board` asks for: the first bytes of a project file, an open document's first, each read once into `known`."""
        texts = self._core.documents.texts()

        def read(path: str) -> str | None:
            if path not in known:
                text = project_text(self._root, texts, path)
                known[path] = None if text is None else text[:_FIRST_BYTES]
            return known[path]

        return read

    def _files_changed(self, paths: set[str]) -> None:
        """Only the files that changed are read again: the board comes or goes with them, and with what imports them."""
        changed = {path for path in paths if path.endswith(".py") and not is_vendored(path)}
        if not changed:
            return
        for path in changed:
            self._texts.pop(path, None)
        self._look()

    def _give_back(self) -> None:
        if self._core.makers.get("python") == self.run_file:
            del self._core.makers["python"]

    def _say_board(self, program: list[str]) -> None:
        if self._for:
            self._core.makers["python"] = self.run_file
        else:
            self._give_back()
        if self._is_for_a_board(program):
            self._core.board.show(ProjectsBoard(TITLE, USB, load="micropython.load"))
            self._shown = True
        elif self._shown:
            self._core.board.show(None)
            self._shown = False

    # Running a file there

    def run_file(self, path: str) -> str | None:
        """Run the file on the board; None when it is for none, and Run File does what it did before."""
        read = self._reader({})
        if (text := read(path)) is None:  # a link that leads out of the project, too
            return None
        if not for_a_board(read, path) and not (self._shown and goes_on_a_board(self._core.workspace.files(), path, text)):
            return None
        if CALLER.get() is not None:
            raise ValueError(f"{path} is for the board that is plugged in, and only the user starts programs there")
        python, port = self._python(), the_port(TITLE, USB, self._core.serial.device)
        program = Program([python, "-I", "-u", str(_PROGRAM), "run", port, str(self._root), path], self._root, {})
        with self._core.serial.lent():
            finished = self._core.programs.answered(path, program)
        return exit_line(finished)

    def _python(self) -> str:
        """The Python that reaches a board: the one of Candide's tools environment, where mpremote is."""
        if not tools.has("mpremote"):
            raise ValueError(_NONE)
        return str(tools.executable("python"))

    # Copying the project there

    def load(self) -> RunResult:
        """Copy the project's files to the board: those a program there reads."""
        files = [each for each in to_copy(self._core.workspace.files()) if is_own_file(self._root, each[0])]
        if not files:
            raise ValueError(_NO_FILE)
        self._check_small_enough(files)
        python, port = self._python(), the_port(TITLE, USB, self._core.serial.device)
        argv = [python, "-I", "-u", str(_PROGRAM), "copy", port, str(self._root)]
        with tempfile.TemporaryDirectory(prefix="candide-micropython-") as kept:
            listing = pathlib.Path(kept) / "files.json"
            listing.write_text(json.dumps(files), encoding="utf-8")
            with self._core.serial.lent():
                finished = self._jobs.run(_CHANNEL, [*argv, str(listing)], self._root, cancellable=True)
        self._say_help(finished)
        return result_of(finished, command=" ".join(argv))

    def cancel(self) -> str:
        """Stop the copy to the board: the files that are there already stay."""
        return "stopped" if self._jobs.cancel_all() else "Nothing is running"

    def _check_small_enough(self, files: list[tuple[str, str]]) -> None:
        """A board has little memory: what is more than it takes is said before anything is written."""
        if len(files) > _MOST_FILES:
            raise ValueError(f"{len(files)} files is more than a board takes at once ({_MOST_FILES}): nothing was copied")
        size = sum(_size_of(self._root / path) for path, _place in files)
        if size > _MOST_BYTES:
            raise ValueError(f"{size / (1 << 20):.1f} MB is more than a board takes at once (4 MB): nothing was copied")

    def _say_help(self, finished: Finished) -> None:
        """Under what it said: what to do about a port that may not be opened. The console keeps the last run only."""
        if finished.exit_code == 0 or not (lines := _help(finished.lines)):
            return
        run = self._core.output.start(f"{TITLE}: not copied", "build", self._root)
        self._core.output.write(run, [*finished.lines, "", *lines])
        self._core.output.finish(run, "", "muted")

    # What is to install

    def install(self) -> str:
        """Install mpremote, which reaches the boards, among Candide's own tools."""
        tools.install(_MPREMOTE)
        return "mpremote is installed"

    def _tool_checks(self) -> list[setup.Check]:
        """Only while the project is for a board: another one is never told of it."""
        if not self._for:
            return []
        found = str(tools.executable("mpremote")) if tools.has("mpremote") else ""
        why = "Runs MicroPython programs on their board and copies them there"
        return [setup.Check("mpremote", why, found, needed=self._shown, fix=setup.OwnCommand("micropython.install"))]


def _size_of(path: pathlib.Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _help(said: tuple[str, ...]) -> list[str]:
    """For the user to read and do: Candide never does."""
    return serial_rights() if any("failed to access" in line or "ermission denied" in line for line in said) else []
