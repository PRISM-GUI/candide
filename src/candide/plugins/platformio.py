"""PlatformIO projects: built and loaded by pio, through the same jobs and facts as an Arduino sketch. The environment is
chosen per project and kept out of platformio.ini, which is never written."""

from __future__ import annotations

import contextlib
import json
import logging
import pathlib
import re
import time

from candide.core import machine
from candide.core.board import Board as ProjectsBoard
from candide.core.board_addresses import BoardAddresses
from candide.core.facts import Fact
from candide.core.files import write_atomic
from candide.core.programs import find
from candide.core.serial_port import ports
from candide.core.setup import Check, Typed
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins import platformio_project
from candide.plugins.build_model import BuildModel
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import diagnostics
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.platformio_code import PlatformioCode
from candide.plugins.platformio_project import Environment

_LOGGER = logging.getLogger(__name__)
_CLI = "pio"
_FOLDER = ".pio"  # where pio builds, and the name these jobs run under
_NO_ANSI = {"PLATFORMIO_NO_ANSI": "true"}  # Candide reads what it says
_NAME = re.compile(r"[A-Za-z0-9_.-]+", re.ASCII)


class PlatformioError(ValueError):
    """What was asked cannot be done; the message says why."""


def activate(core):
    root = core.workspace.root
    if not (root / platformio_project.FILE).is_file() or (root / "meson.build").is_file() or _is_cmakes_own(root):
        return None
    return PlatformioPlugin(core).stop


def _is_cmakes_own(root: pathlib.Path) -> bool:
    """A CMakeLists.txt, but for the one ESP-IDF wants, which pio builds too."""
    with contextlib.suppress(OSError):
        return "IDF_PATH" not in (root / "CMakeLists.txt").read_text(encoding="utf-8", errors="replace")
    return False


class _Build:
    name = "platformio"

    def folders(self) -> list[BuildFolder]:
        return []  # none to choose or to set up


class PlatformioPlugin(BuildPlugin):
    title = "PlatformIO"
    file = platformio_project.FILE

    def __init__(self, core):
        self._root = core.workspace.root
        self._full = ""  # how full the chip is, as last built
        self._chosen = ""  # the environment kept for this project
        super().__init__(core, _Build())
        core.commands.command("platformio.load", always_asks=True)(self.load)
        core.tool_checks.append(self._tool_checks)
        core.serial.explained = BoardAddresses(self._root, self._built_program)
        self._unwatch = core.workspace.observe(self._files_changed)
        self._say_board()
        self._code = PlatformioCode(core, self._compiledb)

    def stop(self) -> None:
        self._unwatch()
        super().stop()

    def _commands(self):
        return {
            "model": (self.model, False),
            "build": (self.build, True),
            "cancel": (self.cancel, False),
            "boards": (self.boards, False),
            "use_board": (self.use_board, True),
        }

    def model(self) -> BuildModel:
        """A project is one program, without targets nor tests."""
        return BuildModel(self._root)

    # Which environment

    def boards(self) -> dict[str, str]:
        """The environments of platformio.ini, each with its board: names for platformio.use_board."""
        return {environment.name: _kinds(environment) for environment in self._there()}

    def use_board(self, board: str) -> str:
        """Build and load for the environment `board`; the choice is kept for this project, not written in platformio.ini."""
        self._check_trusted()
        if not _NAME.fullmatch(board) or board.startswith("-"):
            raise PlatformioError(f"{board!r} is no name of an environment: letters, digits, ., _ and -, not starting with -")
        there = {environment.name: environment for environment in self._there()}
        if board not in there:
            raise PlatformioError(f"no environment named {board!r}")
        self._chosen = board
        self._keep()
        self._full = ""
        self._say_board()
        return _title(there[board])

    def _there(self) -> list[Environment]:
        return platformio_project.environments(self._text())

    def _text(self) -> str:
        return self._core.runner.read_text(self._root / platformio_project.FILE) or ""

    def _current_environment(self) -> Environment | None:
        """The one chosen, while it still exists; else the default one."""
        there = self._there()
        chosen = next((each for each in there if each.name == self._chosen), None)
        if chosen is not None:
            return chosen
        name = platformio_project.default_name(self._text())
        return next((each for each in there if each.name == name), None)

    def _restore(self, saved: dict) -> None:
        chosen = saved.get("environment")
        self._chosen = chosen if isinstance(chosen, str) else ""

    def _keep(self) -> None:
        """The choice, in Candide's own folder, never in platformio.ini."""
        if self._core.persist_dir is None:
            return
        try:
            kept = {**self._saved(), "environment": self._chosen}
            write_atomic(self._core.persist_dir / f"{self._build.name}.json", json.dumps(kept))
        except OSError:
            _LOGGER.exception("cannot save the chosen environment")

    def _files_changed(self, paths: set[str]) -> None:
        if platformio_project.FILE in paths:
            self._say_board()

    def _say_board(self) -> None:
        environment = self._current_environment()
        title = _title(environment) if environment is not None else "PlatformIO"
        speed = environment.speed if environment is not None else 9600
        self._core.board.show(ProjectsBoard(title, build="platformio.build", load="platformio.load", note=self._full, speed=speed))

    # Building and loading

    def build(self) -> RunResult:
        """Build the project for the chosen environment; the compiler's errors and warnings become facts."""
        self._check_trusted()
        argv = [self._program(), "run", *self._for_environment(), "--jobs", str(self._most_at_once or machine.processors()), *self._only_build()]
        started = time.monotonic()
        finished = self._jobs.run(_FOLDER, argv, self._root, cancellable=True, env=_NO_ANSI)
        result = self._ran(finished, argv, started)
        if finished.exit_code == 0:
            self._code.after_build()
        return result

    def load(self) -> RunResult:
        """Build the project and write it to the flash of the board, which starts it: it takes the place of the one before."""
        self._check_trusted()
        argv = [self._program(), "run", *self._for_environment(), "--jobs", str(self._most_at_once or machine.processors()),
                "--target", "upload", "--upload-port", self._port()]
        started = time.monotonic()
        with self._core.serial.lent():
            finished = self._jobs.run(_FOLDER, argv, self._root, cancellable=False, env=_NO_ANSI)
        return self._ran(finished, argv, started)

    def _only_build(self) -> list[str]:
        """Always a target, and one that only builds: without it pio does what `targets` in the project's file names, which
        may be to write to the board. A program for this computer has no buildprog."""
        environment = self._current_environment()
        return ["--target", "checkprogsize" if environment is not None and environment.platform == "native" else "buildprog"]

    def _for_environment(self) -> list[str]:
        """`--environment NAME`, when there is one; a name pio cannot be passed is refused."""
        environment = self._current_environment()
        if environment is None:
            return []
        name = environment.name
        if not _NAME.fullmatch(name) or name.startswith("-"):
            raise PlatformioError(f"{name!r} is no name to pass to pio: letters, digits, ., _ and -, not starting with -")
        return ["--environment", name]

    def _compiledb(self) -> list[str]:
        """`pio run --target compiledb` for the chosen environment: how each file is compiled, asked after a build."""
        return [self._program(), "run", *self._for_environment(), "--target", "compiledb"]

    def _ran(self, finished: Finished, argv: list[str], started: float) -> RunResult:
        """What a run left: the compiler's messages as facts, and how full the chip is."""
        found = self._found(finished)
        self._replace_facts(BUILD_SOURCE, found)
        if not finished.cancelled:
            ok = finished.exit_code == 0
            self._core.facts.record(BUILD_SOURCE, found, commit=self._core.commit(), ok=ok, seconds=time.monotonic() - started)
        if finished.exit_code == 0:
            self._full = platformio_project.usage(finished.lines)
            self._say_board()
        severities = [fact.data["severity"] for fact in found]
        return result_of(
            finished, command=" ".join(argv), errors=severities.count("error"), warnings=severities.count("warning"),
            note=self._full if finished.exit_code == 0 else "",
        )

    def _found(self, finished: Finished) -> list[Fact]:
        """What the compiler says; the warnings below .pio/ are the libraries', not the user's."""
        found = diagnostics(finished.lines, self._root, self._root)
        return [fact for fact in found if fact.data["severity"] == "error" or ".pio" not in pathlib.PurePath(fact.location.path).parts]

    def _check_trusted(self) -> None:
        if not Trust().trusts(self._root):
            raise PlatformioError("trust this folder first: building it runs what its files name")

    def _program(self) -> str:
        if (found := find(_CLI, outside=[self._root])) is None:
            raise PlatformioError("PlatformIO is not installed: File > Set Up Tools says how to get it")
        return found

    def _port(self) -> str:
        """The one open in the Board panel, else the only one plugged in."""
        if device := self._core.serial.device:
            return device
        there = ports()
        if len(there) == 1:
            return there[0].device
        why = "no serial port is plugged in" if not there else "several serial ports are plugged in: open the board's in the Board panel"
        raise PlatformioError(f"where is the board? {why[0].upper()}{why[1:]}")

    def _built_program(self) -> tuple[pathlib.Path, tuple[str, ...]] | None:
        # simplify: as last built, which may be newer than the board's. Upgrade: keep a copy of what is loaded.
        environment = self._current_environment()
        if environment is None or not Trust().trusts(self._root):
            return None
        commands = self._core.compile_commands
        program = self._root / _FOLDER / "build" / environment.name / "firmware.elf"
        return program, commands.compilers if commands is not None else ()

    # What is to install

    def _tool_checks(self) -> list[Check]:
        found = find(_CLI, outside=[self._root]) or ""
        return [Check("pio", "Builds PlatformIO projects and loads them", found, needed=True, fix=Typed("uv tool install platformio"))]


def _title(environment: Environment) -> str:
    """As the Board panel names it: uno  (atmelavr, uno)."""
    kinds = _kinds(environment)
    return f"{environment.name}  ({kinds})" if kinds else environment.name


def _kinds(environment: Environment) -> str:
    return ", ".join(filter(None, (environment.platform, environment.board)))
