"""MicroPython: the project's files run on the board that is plugged in, and are copied to it. The board is shown when one of the
project's own files imports a module only a board has."""

from __future__ import annotations

import json
import pathlib
import tempfile
import threading
from collections.abc import Callable, Iterator

from candide.core import serial_port, setup, tools
from candide.core.board import Board as ProjectsBoard
from candide.core.by_files import ByFiles
from candide.core.board_names import has_stubs, stubs_folder
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.files import is_own_file, project_text
from candide.core.micropython import (
    STUBS,
    USB,
    for_a_board,
    goes_on_a_board,
    imports,
    is_beside_the_program,
    kind_of_board,
    made_for_a_board,
    runs_on_a_board,
    searched_by_the_board,
    starts_a_board,
    to_copy,
)
from candide.core.pyright_settings import sets_its_own_stubs
from candide.core.python_checks import CONFIGURATIONS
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
_NO_BOARD = "This project is for no board: there are no names to get"
_FIRST_BYTES = 8 << 10  # of a file, when the project is looked at
_READ_FIRST = 300  # files of the project at activation, those nearest the top first
_MOST_FILES = 500
_MOST_BYTES = 4 << 20
_LOAD = "micropython.load"
_OTHERS = ("platformio.ini", "idf_component.yml")  # what another plugin builds for a board of its own
_BUILDS = ("CMakeLists.txt", "Makefile", "Cargo.toml", "meson.build")


def _may_have_one(core: Core) -> bool | None:
    """Unless another plugin has this project's board, or builds it for one. The project may get its first file for a board later."""
    board, root = core.board.now, core.workspace.root
    others = any((root / other).is_file() for other in _OTHERS) or any(root.glob("*.ino"))
    return (board is None or board.load == _LOAD) and not others or None


activate = ByFiles(_may_have_one, lambda core, _wanted: MicroPythonPlugin(core).stop, ())


class MicroPythonPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._jobs = Jobs(core.runner, core.output)
        self._texts: dict[str, str | None] = {}  # the first bytes of the files looked at, None for one that is not there
        self._for: set[str] = set()  # the project's files that say a board
        self._shown = False
        self._kind = "rp2"  # of board the project is for, once it is one
        self._plain: set[str] = set()  # those that say none, and go there with the others
        self._naming = threading.Lock()  # a look and what installs the names say them on threads of their own
        self._wants_names = False  # whether the editor could read the board's modules, with stubs it does not have
        self._unwatch: Callable[[], None] = lambda: None
        core.micropython = self
        core.commands.command(_LOAD, always_asks=True)(self.load)
        core.commands.command("micropython.cancel")(self.cancel)
        core.commands.command("micropython.install", mutating=True)(self.install)
        core.commands.command("micropython.install_names", mutating=True)(self.install_names)
        core.tool_checks.append(self._tool_checks)
        self._look()
        self._unwatch = core.workspace.observe(self._files_changed)

    def stop(self) -> None:
        """Gives back what it lent the project: the observer, the maker, the board, its names and the tool check."""
        self._unwatch()
        self._give_back()
        if self._shown:
            self._core.board.show(None)
            self._shown = False
        if self._core.micropython is self:  # else these names are the ones another plugin lent the project
            self._core.micropython = None
            self._core.board_names.forget()
        self._jobs.cancel_all()
        if self._tool_checks in self._core.tool_checks:
            self._core.tool_checks.remove(self._tool_checks)

    # Whether the project is for a board

    def _first_files(self) -> list[str]:
        """The project's own Python files, a board's first ones before the others, those nearest the top first."""
        files = (path for path in self._core.workspace.files() if path.endswith(".py") and not is_vendored(path))
        return sorted(files, key=lambda path: (not starts_a_board(path), path.count("/"), path))[:_READ_FIRST]

    def _look(self) -> None:
        files, read = self._first_files(), self._reader(self._texts)
        self._for = {path for path in files if for_a_board(read, path)}
        self._say_board([path for path in files if not is_beside_the_program(path)])
        self._say_names(read)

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
        names = any(path in CONFIGURATIONS or path.startswith("typings/") for path in paths)
        if not changed and not names:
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
            self._core.board.show(ProjectsBoard(TITLE, USB, load=_LOAD))
            self._shown = True
        elif self._shown:
            self._core.board.show(None)
            self._shown = False

    # The names of the board's modules, which the editor reads the files for a board with

    @property
    def wants_names(self) -> bool:
        """Whether the editor could read the board's modules: the project is for a board, whose stubs are not there yet."""
        return self._wants_names

    def _say_names(self, read: Callable[[str], str | None]) -> None:
        """What the editor needs to know of the board's modules: the kind of board, and the stubs of it that are there. A project
        that brings its own names says nothing of them."""
        with self._naming:
            if not self._shown:
                self._wants_names = False
                self._core.board_names.forget()
                return
            files = self._core.workspace.files()
            self._plain = {path for path, _place in to_copy(files) if (text := self._texts.get(path)) is not None and runs_on_a_board(text)}
            self._kind = self._kind_of_board(read)
            own = sets_its_own_stubs(self._root)
            self._wants_names = not own and not has_stubs(self._kind)
            stubs = None if own or self._wants_names else stubs_folder(self._kind)
            folders = [self._root / folder for folder in searched_by_the_board(files)]
            self._core.board_names.say(self._is_a_file_of_the_board, stubs, folders, has_its_own=own)

    def _kind_of_board(self, read: Callable[[str], str | None]) -> str:
        """By the modules that the files which say a board import; by the ports plugged in, only when none of them tells."""
        imported = {name for path in sorted(self._for) for name in imports(read(path) or "")}
        return kind_of_board(imported, _ports())

    def _is_a_file_of_the_board(self, path: str) -> bool:
        """The editor's question, on any thread and at each letter typed: what the last look found, as Run File runs them there."""
        return path in self._for or path in self._plain

    def install_names(self) -> str:
        """Get what the editor needs to know the names of the board's modules."""
        if not self._shown:
            raise ValueError(_NO_BOARD)
        tools.install_into(stubs_folder(self._kind), STUBS[self._kind])
        self._say_names(self._reader(self._texts))
        return "The editor knows the names of the board now"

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


def _ports() -> Iterator[str]:
    """The numbers of the USB sockets plugged in, read only when no module tells the kind of board."""
    for port in serial_port.ports():
        yield port.usb


def _size_of(path: pathlib.Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _help(said: tuple[str, ...]) -> list[str]:
    """For the user to read and do: Candide never does."""
    return serial_rights() if any("failed to access" in line or "ermission denied" in line for line in said) else []
