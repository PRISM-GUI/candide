"""Arduino sketches: built and loaded by arduino-cli, through the same jobs and facts as a Meson or CMake build. The board is the
one of sketch.yaml; the sketch of a library of Arduino, kept by Candide, is one of its examples, built against the library's own
files."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from dataclasses import replace

from candide.core.board import Board as ProjectsBoard
from candide.core.board_addresses import BoardAddresses
from candide.core.build_sources import is_a_part_of_esp_idf
from candide.core.facts import Fact
from candide.core.files import is_own_file, read_regular, write_atomic, write_bytes_atomic
from candide.core.programs import find
from candide.core.serial_port import SPEEDS, port_of, ports
from candide.core.setup import Check, Typed, install, package_manager
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins.arduino_code import SketchCode
from candide.plugins.arduino_shelf import Shelf
from candide.plugins.arduino_sketch import (
    FILE, ArduinoError, Board, NoBoard, board_of, example_sketches, installed_boards, installed_platforms, is_library, main_file, may_download,
    said_board, speed_of, usage, usual_boards, with_board,
)
from candide.plugins.build_model import BuildModel
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import diagnostics
from candide.plugins.mcu import serial_rights
from candide.plugins.meson_jobs import Finished, RunResult

_log = logging.getLogger(__name__)
_CLI = "arduino-cli"
_FOLDER = "build/arduino"
_OURS = "arduino"  # where a library is built, in the folder of Candide's own: never in the library
_NOT_COPIED = shutil.ignore_patterns("build", ".*")
_IN_ENGLISH = {"ARDUINO_LOCALE": "en"}  # Candide reads what it says
_SECONDS = 30
_MOST_BYTES = 1 << 20  # of sketch.yaml
_OTHERS = ("meson.build", "CMakeLists.txt", "Cargo.toml", "fpga.toml", "platformio.ini")
_NOT_IN_SYNC = "not in sync"  # avrdude's words for a board that does not answer as expected


def activate(core):
    root = core.workspace.root
    if main_file(root) is not None:
        return None if any((root / other).is_file() for other in _OTHERS) else ArduinoPlugin(core).stop
    if is_library(root) and example_sketches(core.workspace.files()) and not _built_another_way(root):
        return ArduinoPlugin(core).stop
    return None


def _built_another_way(root: pathlib.Path) -> bool:
    """Whether something else builds the folder: an Arduino library is often a component of ESP-IDF too, whose CMakeLists.txt
    is no project of its own, and platformio.ini wins over a library as it does over a sketch."""
    return any(
        (root / other).is_file() and not (other == "CMakeLists.txt" and is_a_part_of_esp_idf(root, other)) for other in _OTHERS
    )


class _Build:
    name = "arduino"

    def folders(self) -> list[BuildFolder]:
        return []  # none to choose or to set up


class ArduinoPlugin(BuildPlugin):
    title = "Arduino"
    file = FILE

    def __init__(self, core):
        self._root = core.workspace.root
        self._library = is_library(self._root) and main_file(self._root) is None  # its sketches are its examples
        self._full = ""  # how full the chip is, as last built
        self._choices: dict[str, str] = {}  # of a library: its example and its board, where they could not be written
        self._made_of: pathlib.Path | None = None  # the .ino file of the last build that went well
        self._built_for: str | None = None  # what sketch.yaml said when the last build that went well began
        self._shelf = Shelf(self._ask, self._install, self._known_board)
        super().__init__(core, _Build())
        core.commands.command("arduino.load", always_asks=True)(self.load)
        core.tool_checks.append(self._tool_checks)
        core.serial.explained = BoardAddresses(self._root, self._built_program)
        self._unwatch = core.workspace.observe(self._files_changed)
        self._say_board()
        self._code = SketchCode(core, self._sketch, self._may_say_commands, self._code_words)
        self._code.look()

    def stop(self) -> None:
        self._unwatch()
        self._code.stop()
        super().stop()

    def _commands(self):
        return {
            "model": (self.model, False),
            "boards": (self.boards, False),
            "use_board": (self.use_board, True),
            "sketches": (self.sketches, False),
            "use_sketch": (self.use_sketch, True),
            "lacking": (self._shelf.lacking, False),
            "libraries": (self._shelf.libraries, False),
            "install_library": (self._shelf.install_library, True),
            "install_compiler": (self._shelf.install_compiler, True),
            "examples": (self._shelf.examples, False),
            "build": (self.build, True),
            "cancel": (self.cancel, False),
        }

    def model(self) -> BuildModel:
        """A sketch is one program, without targets nor tests."""
        return BuildModel(self._root)

    # Which sketch, of a library

    def sketches(self) -> list[str]:
        """The example sketches of a library, the one that is built first, by their paths in the project; none for a sketch."""
        return list(self._examples())

    def use_sketch(self, path: str) -> str:
        """Choose the example that is built and loaded from now on: it is kept outside the library."""
        self._check_trusted()
        found = self._examples()
        if path not in found:
            raise ArduinoError(f"{path!r} is no example of this library: they are {', '.join(found) or 'none'}")
        self._keep(sketch=path)
        self._forget_how_full()
        return path

    def _examples(self) -> tuple[str, ...]:
        """Those of a library, the chosen one first: one that is gone, or that is no name of an example, is left out."""
        if not self._library:
            return ()
        found = tuple(path for path in example_sketches(self._core.workspace.files()) if is_own_file(self._root, path))
        chosen = self._chosen("sketch")
        return (chosen, *[path for path in found if path != chosen]) if chosen in found else found

    def _example_folder(self) -> pathlib.Path | None:
        """Where the example that is built stands; None for a sketch."""
        found = self._examples()
        return self._root / pathlib.PurePosixPath(found[0]).parent if found else None

    # What Candide keeps of the sketch, outside the library

    def _chosen(self, name: str) -> str:
        """What was kept under `name`, "" when nothing or something else was."""
        kept = {**self._saved(), **self._choices}.get(name)
        return kept if isinstance(kept, str) else ""

    def _keep(self, **values: str) -> None:
        """Written where Candide keeps what it knows of the project, as build_plugin does: never in the user's library. Where nothing can
        be written, it holds until the window closes."""
        try:
            if self._core.persist_dir is None:
                self._choices |= values
            else:
                write_atomic(self._core.persist_dir / f"{self._build.name}.json", json.dumps({**self._saved(), **values}))
        except OSError:
            _log.exception("cannot keep the choices about the sketch")
            self._choices |= values
        self._code.look_again()  # no file of the project says that another example, or board, is compiled

    def _forget_how_full(self) -> None:
        """Another sketch or board is what is built: what was said of the one before says nothing of it."""
        self._full = ""
        self._say_board()

    # Which board

    def boards(self) -> dict[str, str]:
        """The boards a sketch can be for, those plugged in first, then the usual ones and those of the platforms arduino-cli has:
        names for arduino.use_board."""
        there = installed_boards(self._ask(["board", "listall", "--json"]))
        plugged = {port.usb for port in ports() if port.usb}
        found = {board.fqbn: board for board in [*there, *usual_boards().values()]}
        in_order = [*usual_boards(), *(board.fqbn for board in there)]
        here = [fqbn for fqbn in in_order if plugged & set(found[fqbn].usb)]
        return {fqbn: found[fqbn].title + ("  (plugged in)" if fqbn in here else "") for fqbn in dict.fromkeys([*here, *in_order])}

    def use_board(self, board: str) -> str:
        """Say that the sketch is for `board`, by arduino-cli's name for it, as arduino:avr:uno: in sketch.yaml, or beside
        Candide's own files for a library, which is never written in."""
        self._check_trusted()
        chosen = board_of(board)
        if self._library:
            self._keep(board=chosen.fqbn)
        else:
            self._write_sketch_file(with_board(self._sketch_file(), board))
        self._forget_how_full()
        return chosen.title

    def _sketch_file(self) -> str:
        """What sketch.yaml says, "" without one."""
        try:
            return read_regular(self._root / FILE, _MOST_BYTES, allow_symlink=False).decode("utf-8")
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeDecodeError) as error:
            why = "is a link" if (self._root / FILE).is_symlink() else "cannot be read"
            raise ArduinoError(f"{FILE} {why}: it is left as it is") from error

    def _write_sketch_file(self, text: str) -> None:
        path = self._root / FILE
        permissions = path.stat().st_mode & 0o777 if path.exists() else 0o644
        write_bytes_atomic(path, text.encode("utf-8"), permissions)

    def _said_file(self) -> pathlib.Path:
        """The sketch.yaml that says the board: that of the example, for a library."""
        folder = self._example_folder()
        return (folder if folder is not None else self._root) / FILE

    def _board(self) -> Board | None:
        """The board of the sketch; for a library, the one that was chosen, else that of its example."""
        if not self._library:
            return said_board(self._read(self._root / FILE))
        folder = self._example_folder()
        return self._kept_board() or (said_board(self._read(folder / FILE)) if folder is not None else None)

    def _kept_board(self) -> Board | None:
        try:
            return board_of(kept) if (kept := self._chosen("board")) else None
        except ArduinoError:
            return None  # a value of another kind, or no name of a board: ignored

    def _known_board(self) -> Board:
        if (board := self._board()) is None:
            kept = "Candide keeps it for this library" if self._library else f"{FILE} keeps it"
            raise NoBoard(f"which board is this for? Build > Board\u2026 chooses it, and {kept}")
        return board

    def _read(self, path: pathlib.Path) -> str:
        """"" for what is not there, or is a link: opening a folder reads it."""
        try:
            return read_regular(path, _MOST_BYTES, allow_symlink=False).decode("utf-8", "replace")
        except OSError:
            return ""

    def _say_board(self) -> None:
        try:
            board = self._board()
        except ArduinoError:
            board = None  # said when it is built
        speed = speed_of((self._read(path) for path in self._sources()), SPEEDS)
        title, usb = (board.title, board.usb) if board else ("Arduino", ())
        self._core.board.show(ProjectsBoard(title, usb, build="arduino.build", load="arduino.load", note=self._full, speed=speed))

    def _sources(self) -> list[pathlib.Path]:
        """The .ino files that say the speed of the port: those of the sketch, or of the example that is built."""
        folder = self._example_folder() if self._library else self._root
        return sorted(folder.glob("*.ino")) if folder is not None else []

    def _files_changed(self, paths: set[str]) -> None:
        if any(path == FILE or path.endswith((f"/{FILE}", ".ino")) for path in paths):
            if self._made_of is not None and self._made_of != self._main_file():
                self._full = ""  # the example that was built is gone: another one is, next
            self._say_board()

    # Building and loading

    def build(self) -> RunResult:
        """Compile the sketch for its board; errors and warnings become facts."""
        board = self._check_ready()
        with self._sketch() as sketch:
            return self._compile_sketch(board, sketch)

    def load(self) -> RunResult:
        """Build the sketch and write it to the flash of the board, which starts it: it takes the place of the one before."""
        board, port = self._check_ready(), self._port()
        with self._sketch() as sketch:
            built = self._compile_sketch(board, sketch)
            return self._upload(board, port, sketch, built) if built.exit_code == 0 and not built.cancelled else built

    def _upload(self, board: Board, port: str, sketch: pathlib.Path, built: RunResult) -> RunResult:
        argv = [self._program(), "upload", "--no-color", "--port", port, *self._for_a_library(board, False), "--input-dir", str(self._output()), str(sketch)]
        with self._core.serial.lent():
            loaded = self._jobs.run(_FOLDER, argv, self._root, cancellable=False, env=_IN_ENGLISH)
        if loaded.exit_code != 0:
            self._show_help(board, loaded)
        return replace(result_of(loaded, command=" ".join(argv)), note=built.note if loaded.exit_code == 0 else "")

    def _output(self) -> pathlib.Path:
        """Where the build writes: the project's own folder, but for a library, whose folder is the user's."""
        if self._library and self._core.persist_dir is not None:
            return self._core.persist_dir / _OURS
        return self._root / _FOLDER

    def _for_a_library(self, board: Board, with_library: bool) -> list[str]:
        """The board, and the library's own files to compile it against: arduino-cli reads both, as a library's sketch.yaml
        says neither."""
        if not self._library:
            return []
        return ["-b", board.fqbn, *(["--library", str(self._root)] if with_library else [])]

    def _check_ready(self) -> Board:
        self._check_trusted()
        self._program()
        self._check_where_it_builds()
        return self._known_board()

    def _check_where_it_builds(self) -> None:
        """Nothing goes where a link leads out of the project: a cloned project's link could lead anywhere."""
        out = self._output()
        if out.is_relative_to(self._root) and not out.resolve().is_relative_to(self._root.resolve()):
            raise ArduinoError("build leads out of the project, by a link: nothing is written there")

    def _check_trusted(self) -> None:
        if not Trust().trusts(self._root):
            raise ArduinoError("trust this folder first: building it runs what its files name")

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

    @contextlib.contextmanager
    def _sketch(self) -> Iterator[pathlib.Path]:
        """arduino-cli wants the folder of blink.ino to be named blink: another one, as an agent's copy of the project, is copied
        into one of that name for as long as it takes. The folder of an example is named as its .ino file already."""
        if (example := self._example_folder()) is not None:
            yield example
            return
        main = main_file(self._root)
        if main is None:
            raise ArduinoError("the folder has no sketch any more: a .ino file of its name")
        if main.stem == self._root.name:
            yield self._root
            return
        with tempfile.TemporaryDirectory(prefix="candide-sketch-") as folder:
            yield pathlib.Path(shutil.copytree(self._root, pathlib.Path(folder) / main.stem, ignore=_NOT_COPIED, symlinks=True))

    def _main_file(self) -> pathlib.Path | None:
        """The .ino file the program is named after: that of the sketch, or of the example that is built."""
        folder = self._example_folder()
        return main_file(folder) if folder is not None else main_file(self._root)

    def _compile_sketch(self, board: Board, sketch: pathlib.Path) -> RunResult:
        argv = [
            self._program(), "compile", "--no-color", "--warnings", "more", "--jobs", str(self._most_at_once),
            *self._for_a_library(board, True), "--build-path", str(self._output()), str(sketch),
        ]
        said, started = self._read(sketch / FILE), time.monotonic()
        finished = self._jobs.run(_FOLDER, argv, self._root, cancellable=True, env=_IN_ENGLISH)
        self._shelf.built(finished.lines if finished.exit_code else ())
        found = self._found(finished, sketch)
        self._replace_facts(BUILD_SOURCE, found)
        if not finished.cancelled:
            ok = finished.exit_code == 0
            self._core.facts.record(BUILD_SOURCE, found, commit=self._core.commit(), ok=ok, seconds=time.monotonic() - started)
        if finished.exit_code == 0:
            self._built_for, self._made_of = said, self._main_file()
            self._code.look_again()
            self._full = usage(finished.lines)
            self._say_board()
        severities = [fact.data["severity"] for fact in found]
        return result_of(
            finished, command=" ".join(argv), errors=severities.count("error"), warnings=severities.count("warning"),
            note=self._full if finished.exit_code == 0 else "",
        )

    def _built_program(self) -> tuple[pathlib.Path, tuple[str, ...]] | None:
        # simplify: as last built, which may be newer than the board's. Upgrade: keep a copy of what is loaded.
        main, commands = self._made_of or self._main_file(), self._core.compile_commands
        if main is None or not Trust().trusts(self._root):
            return None
        return self._output() / f"{main.name}.elf", commands.compilers if commands is not None else ()

    def _found(self, finished: Finished, sketch: pathlib.Path) -> list[Fact]:
        """What the compiler says of the sketch, and the errors only of the libraries that are not the project: their warnings
        are not the user's. Those of the library's own files are, and they are kept. It names the files as they really are,
        behind a link or in the copy: an example is in the project already, where the compiler names it."""
        places = set() if self._library else {str(place) for place in (sketch, sketch.resolve())}
        lines = [_moved(line, places, str(self._root)) for line in finished.lines]
        found = dict.fromkeys(lines)  # a sketch is compiled more than once: to find its libraries, then for good
        facts = diagnostics(found, self._output(), self._root)
        return [fact for fact in facts if fact.data["severity"] == "error" or not pathlib.PurePath(fact.location.path).is_absolute()]

    def _show_help(self, board: Board, loaded: Finished) -> None:
        """Under what the loader said: the console keeps the last run only."""
        help = _help(board, loaded.lines)
        run = self._core.output.start(f"{board.title}: not loaded", "build", self._root)
        self._core.output.write(run, [*loaded.lines, "", f"Is the {board.title} plugged in?", *help])
        self._core.output.finish(run, "", "muted")

    # What is to install

    def _install(self, arguments: list[str]) -> RunResult:
        self._check_trusted()
        argv = [self._program(), *arguments]
        result = result_of(self._jobs.run(_FOLDER, argv, pathlib.Path.home(), cancellable=True, env=_IN_ENGLISH), command=" ".join(argv))
        if result.exit_code == 0:
            self._code.look_again()
            self._core.post(self._read_libraries_again)
        return result

    def _read_libraries_again(self) -> None:
        """The language server looks for them when it starts."""
        if (server := self._core.code_model.provider_of("arduino")) is not None:
            server.restart()

    def _ask(self, arguments: list[str]) -> str:
        """What arduino-cli answers, "" when it does not. Not from the project's folder, where some versions of it read a
        configuration, nor for one that is not trusted."""
        program, lines = find(_CLI, outside=[self._root]), []
        if program is None or not Trust().trusts(self._root):
            return ""
        try:
            handle = self._core.runner.run([program, *arguments], pathlib.Path.home(), lines.append, env=_IN_ENGLISH)
            return "\n".join(lines) if handle.wait(_SECONDS) == 0 else ""
        except OSError:
            return ""
        except subprocess.TimeoutExpired:
            handle.cancel()
            return ""

    def _may_say_commands(self) -> str:
        """arduino-cli, to be asked how the files are compiled; "" when it is not to run. Only a build that was asked for
        downloads a compiler."""
        file = self._said_file()
        try:
            said = read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", "replace")
        except FileNotFoundError:
            said = ""
        except OSError:  # arduino-cli would read it, and it may name a compiler to download
            return ""
        if os.path.lexists(file.with_suffix(".yml")):  # it reads that one too
            return ""
        with contextlib.suppress(ArduinoError):
            if Trust().trusts(self._root) and self._board() is not None and (said == self._built_for or not may_download(said)):
                return find(_CLI, outside=[self._root]) or ""
        return ""

    def _code_words(self) -> list[str]:
        """What arduino-cli needs to compile the example of a library: its board and the library itself, which no sketch.yaml
        names; none for a sketch."""
        if not self._library or (board := self._board()) is None:
            return []
        return ["-b", board.fqbn, "--library", str(self._root)]

    def _tool_checks(self) -> list[Check]:
        found = find(_CLI, outside=[self._root]) or ""
        checks = [Check("arduino-cli", "Builds Arduino sketches and loads them", found, needed=True, fix=install(_CLI, package_manager()))]
        try:
            board = self._board()
        except ArduinoError:
            return checks  # said when it is built
        there = installed_platforms(self._ask(["core", "list", "--json"])) if found and board else None
        if there is None or "profiles" in self._read(self._said_file()):  # arduino-cli installs what a profile names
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
