"""Arduino sketches: built and loaded by arduino-cli, through the same jobs and facts as a Meson or CMake build. The board is the
one of sketch.yaml."""

from __future__ import annotations

import pathlib
import shutil
import subprocess
import time
from dataclasses import replace

from candide.core.board import Board as ProjectsBoard
from candide.core.facts import Fact
from candide.core.programs import find
from candide.core.serial_port import SPEEDS, port_of, ports
from candide.core.setup import Check, Typed, install, package_manager
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins.arduino_sketch import (
    FILE, ArduinoError, Board, board_of, installed_boards, installed_platforms, main_file, said_board, speed_of, usage, usual_boards, with_board,
)
from candide.plugins.build_model import BuildModel
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import diagnostics
from candide.plugins.mcu import serial_rights
from candide.plugins.meson_jobs import Finished, RunResult

_CLI = "arduino-cli"
_FOLDER = "build/arduino"
_COPY = "build/sketch"  # where a sketch is copied when its folder has not its name, as an agent's copy of the project
_NOT_COPIED = shutil.ignore_patterns("build", ".*")
_IN_ENGLISH = {"ARDUINO_LOCALE": "en"}  # Candide reads what it says
_SECONDS = 30
_OTHERS = ("meson.build", "CMakeLists.txt", "Cargo.toml", "fpga.toml", "platformio.ini")
_NOT_IN_SYNC = "not in sync"  # avrdude's words for a board that does not answer as expected


def activate(core):
    root = core.workspace.root
    if main_file(root) is None or any((root / other).is_file() for other in _OTHERS):
        return None
    return ArduinoPlugin(core).stop


class _Build:
    name = "arduino"

    def folders(self) -> list[BuildFolder]:
        return []  # none to choose or to set up


class ArduinoPlugin(BuildPlugin):
    title = "Arduino"
    file = FILE

    def __init__(self, core):
        self._root = core.workspace.root
        self._full = ""  # how full the chip is, as last built
        super().__init__(core, _Build())
        core.commands.command("arduino.load", always_asks=True)(self.load)
        core.tool_checks.append(self._tool_checks)
        self._unwatch = core.workspace.observe(self._files_changed)
        self._say_board()

    def stop(self) -> None:
        self._unwatch()
        super().stop()

    def _commands(self):
        return {
            "model": (self.model, False),
            "boards": (self.boards, False),
            "use_board": (self.use_board, True),
            "build": (self.build, True),
            "cancel": (self.cancel, False),
        }

    def model(self) -> BuildModel:
        """A sketch is one program, without targets nor tests."""
        return BuildModel(self._root)

    # Which board

    def boards(self) -> dict[str, str]:
        """The boards a sketch can be for, the usual ones and those of the platforms arduino-cli has: names for arduino.use_board."""
        there = installed_boards(self._ask(["board", "listall", "--json"]))
        return {board.fqbn: board.title for board in [*usual_boards().values(), *there]}

    def use_board(self, board: str) -> str:
        """Write in sketch.yaml that the sketch is for `board`, by arduino-cli's name for it, as arduino:avr:uno."""
        chosen, path = board_of(board), self._root / FILE
        text = with_board(self._read(path), board)
        path.write_text(text, encoding="utf-8")
        self._full = ""
        self._say_board()
        return chosen.title

    def _board(self) -> Board | None:
        return said_board(self._read(self._root / FILE))

    def _known_board(self) -> Board:
        if (board := self._board()) is None:
            raise ArduinoError(f"which board is this for? Build > Board\u2026 chooses it, and {FILE} keeps it")
        return board

    def _read(self, path: pathlib.Path) -> str:
        return self._core.runner.read_text(path) or ""

    def _say_board(self) -> None:
        try:
            board = self._board()
        except ArduinoError:
            board = None  # said when it is built
        speed = speed_of((self._read(path) for path in sorted(self._root.glob("*.ino"))), SPEEDS)
        title, usb = (board.title, board.usb) if board else ("Arduino", ())
        self._core.board.show(ProjectsBoard(title, usb, build="arduino.build", load="arduino.load", note=self._full, speed=speed))

    def _files_changed(self, paths: set[str]) -> None:
        if any(path == FILE or path.endswith(".ino") for path in paths):
            self._say_board()

    # Building and loading

    def build(self) -> RunResult:
        """Compile the sketch for its board; errors and warnings become facts."""
        self._check_ready()
        return self._compile_sketch(self._sketch_folder())

    def load(self) -> RunResult:
        """Build the sketch and write it to the flash of the board, which starts it: it takes the place of the one before."""
        board, port = self._check_ready(), self._port()
        sketch = self._sketch_folder()
        built = self._compile_sketch(sketch)
        if built.cancelled or built.exit_code != 0:
            return built
        argv = [self._program(), "upload", "--no-color", "--port", port, "--input-dir", str(self._root / _FOLDER), str(sketch)]
        with self._core.serial.lent():
            loaded = self._jobs.run(_FOLDER, argv, self._root, cancellable=False, env=_IN_ENGLISH)
        if loaded.exit_code != 0:
            self._show_help(board, loaded)
        return replace(result_of(loaded, command=" ".join(argv)), note=built.note if loaded.exit_code == 0 else "")

    def _check_ready(self) -> Board:
        if not Trust().trusts(self._root):
            raise ArduinoError("trust this folder first: building it runs what its files name")
        self._program()
        return self._known_board()

    def _program(self) -> str:
        if (found := find(_CLI, outside=[self._root])) is None:
            raise ArduinoError("arduino-cli is not installed: File > Set Up Tools says how to get it")
        return found

    def _port(self) -> str:
        """The one open in the Board panel, else the board's own, else the only one."""
        if device := self._core.serial.device:
            return device
        there, board = ports(), self._known_board()
        found = port_of(board.usb, there) or (there[0] if len(there) == 1 else None)
        if found is None:
            why = "no serial port is plugged in" if not there else "several serial ports are plugged in: open the board's in the Board panel"
            raise ArduinoError(f"where is the {board.title}? {why[0].upper()}{why[1:]}")
        return found.device

    def _sketch_folder(self) -> pathlib.Path:
        """arduino-cli wants the folder of blink.ino to be named blink."""
        name = main_file(self._root).stem
        if name == self._root.name:
            return self._root
        copy = self._root / _COPY / name
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(self._root, copy, ignore=_NOT_COPIED, symlinks=True)
        return copy

    def _compile_sketch(self, sketch: pathlib.Path) -> RunResult:
        argv = [self._program(), "compile", "--no-color", "--warnings", "more", "--build-path", str(self._root / _FOLDER), str(sketch)]
        started = time.monotonic()
        finished = self._jobs.run(_FOLDER, argv, self._root, cancellable=True, env=_IN_ENGLISH)
        found = self._found(finished, sketch)
        self._replace_facts(BUILD_SOURCE, found)
        if not finished.cancelled:
            ok = finished.exit_code == 0
            self._core.facts.record(BUILD_SOURCE, found, commit=self._core.commit(), ok=ok, seconds=time.monotonic() - started)
        if finished.exit_code == 0:
            self._full = usage(finished.lines)
            self._say_board()
        severities = [fact.data["severity"] for fact in found]
        return result_of(
            finished, command=" ".join(argv), errors=severities.count("error"), warnings=severities.count("warning"),
            note=self._full if finished.exit_code == 0 else "",
        )

    def _found(self, finished: Finished, sketch: pathlib.Path) -> list[Fact]:
        """What the compiler says of the sketch, and the errors only of the libraries: their warnings are not the user's. It
        names the files as they really are, behind a link or in the copy."""
        places = {str(place) for place in (sketch, sketch.resolve())}
        lines = [_moved(line, places, str(self._root)) for line in finished.lines]
        found = dict.fromkeys(lines)  # a sketch is compiled more than once: to find its libraries, then for good
        facts = diagnostics(found, self._root / _FOLDER, self._root)
        return [fact for fact in facts if fact.data["severity"] == "error" or not pathlib.PurePath(fact.location.path).is_absolute()]

    def _show_help(self, board: Board, loaded: Finished) -> None:
        """Under what the loader said: the console keeps the last run only."""
        help = _help(board, loaded.lines)
        run = self._core.output.start(f"{board.title}: not loaded", "build", self._root)
        self._core.output.write(run, [*loaded.lines, "", f"Is the {board.title} plugged in?", *help])
        self._core.output.finish(run, "", "muted")

    # What is to install

    def _ask(self, arguments: list[str]) -> str:
        """What arduino-cli answers, "" when it does not."""
        program, lines = find(_CLI, outside=[self._root]), []
        if program is None:
            return ""
        try:
            handle = self._core.runner.run([program, *arguments], self._root, lines.append, env=_IN_ENGLISH)
            return "\n".join(lines) if handle.wait(_SECONDS) == 0 else ""
        except OSError:
            return ""
        except subprocess.TimeoutExpired:
            handle.cancel()
            return ""

    def _tool_checks(self) -> list[Check]:
        found = find(_CLI, outside=[self._root]) or ""
        checks = [Check("arduino-cli", "Builds Arduino sketches and loads them", found, needed=True, fix=install(_CLI, package_manager()))]
        try:
            board = self._board()
        except ArduinoError:
            return checks  # said when it is built
        there = installed_platforms(self._ask(["core", "list", "--json"])) if found and board else None
        if there is None or "profiles" in self._read(self._root / FILE):  # arduino-cli installs what a profile names
            return checks
        platform = board.platform
        fix = Typed(f"arduino-cli core install {platform}")
        return [*checks, Check(f"{board.title} compiler", f"Builds for the {board.title}", platform if platform in there else "", needed=True, fix=fix)]


def _moved(line: str, places: set[str], root: str) -> str:
    start = next((place for place in places if place != root and line.startswith((f"{place}/", f"{place}\\"))), None)
    return line if start is None else root + line[len(start):]


def _help(board: Board, said: tuple[str, ...]) -> list[str]:
    """For the user to read and do: Candide never does."""
    if any("ermission denied" in line for line in said):
        return serial_rights()
    if board.fqbn == "arduino:avr:nano" and any(_NOT_IN_SYNC in line for line in said):
        return ["Many Nanos have an older bootloader: try Build > Board\u2026 > Arduino Nano (old bootloader)."]
    return []
