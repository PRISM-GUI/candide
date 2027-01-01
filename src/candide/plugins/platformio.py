"""PlatformIO projects: built, loaded and tested by pio, through the same jobs and facts as an Arduino sketch. The environment
is chosen per project and kept out of platformio.ini, which is never written. The tests run on this computer only, in an
environment whose platform is native: on a board, a test would replace its program."""

from __future__ import annotations

import dataclasses
import json
import logging
import pathlib
import re
import shlex
import tempfile
import time
from functools import partial

from candide.core import machine
from candide.core.board import Board as ProjectsBoard
from candide.core.board_addresses import BoardAddresses
from candide.core.build_sources import is_a_part_of_esp_idf
from candide.core.by_files import ByFiles
from candide.core.facts import Fact
from candide.core.files import project_text, write_atomic
from candide.core.programs import find
from candide.core.serial_port import as_it_came, ports
from candide.core.setup import Check, Typed
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins import platformio_project, platformio_tests
from candide.plugins.build_model import BuildModel, Test, TestResult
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
_SUITE_NAME = re.compile(r"[A-Za-z0-9_./-]+", re.ASCII)  # a suite is a path below test/, so it may hold /
_SOURCES = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".ino")  # whose RUN_TESTs are read


class PlatformioError(ValueError):
    """What was asked cannot be done; the message says why."""


def _is_project(core) -> bool | None:
    root = core.workspace.root
    return (root / platformio_project.FILE).is_file() and not (root / "meson.build").is_file() and not _is_cmakes_own(root) or None


activate = ByFiles(_is_project, lambda core, _wanted: PlatformioPlugin(core).stop, (platformio_project.FILE, "CMakeLists.txt"))


def _is_cmakes_own(root: pathlib.Path) -> bool:
    """A CMakeLists.txt, but for those ESP-IDF wants, of a project or of a component: pio builds them too."""
    if not (root / "CMakeLists.txt").is_file() or is_a_part_of_esp_idf(root, "CMakeLists.txt"):
        return False
    return "IDF_PATH" not in (project_text(root, {}, "CMakeLists.txt") or "")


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
        self._made_of: list[str] = []  # platformio.ini and those it names, as last read
        self._written: list[platformio_tests.Written] = []  # the tests of the sources
        self._met: dict[str, Test] = {}  # those only a run tells of: a suite that crashed, a case not read
        self._results: tuple[TestResult, ...] = ()  # of the last run
        super().__init__(core, _Build())
        self._read_tests()
        core.commands.command("platformio.load", always_asks=True)(self.load)
        core.tool_checks.append(self._tool_checks)
        core.serial.explained = BoardAddresses(self._root, self._built_program)
        self._unwatch = core.workspace.observe(self._files_changed)
        self._say_board()
        self._code = PlatformioCode(core, self._compiledb, self._text)

    def stop(self) -> None:
        self._unwatch()
        self._core.serial.explained, self._core.compile_commands = as_it_came, None
        super().stop()

    def _commands(self):
        return {
            "model": (self.model, False),
            "tests": (self.tests, False),
            "build": (self.build, True),
            "test": (self.test, True),
            "test_one": (self.test_one, True),
            "cancel": (self.cancel, False),
            "boards": (self.boards, False),
            "use_board": (self.use_board, True),
        }

    def model(self) -> BuildModel:
        """The project: its tests, read from the sources, and the results of the last run."""
        return BuildModel(self._root, tests=tuple(self._all_tests()), results=self._results)

    def _all_tests(self) -> list[Test]:
        """The tests of the sources, and those only a run told of."""
        written = {test.id for test in self._written}
        environment = self._test_environment_name()
        return [
            *[Test(test.id, (), test.path, test.line, typed=_typed(environment, test.suite)) for test in self._written],
            *(test for id, test in self._met.items() if id not in written),
        ]

    def _test_environment_name(self) -> str:
        """The environment the tests would run in; "" when there is none that pio can be given."""
        try:
            name = self._test_environment().name
            _check_name(name)  # the user is given a command with it, to paste in a shell
            return name
        except PlatformioError:
            return ""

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
        self._made_of, text = platformio_project.files_and_text(partial(project_text, self._root, {}), self._core.workspace.files)
        return text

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
            write_atomic(self._core.persist_dir / f"{self._build.name}.kept", json.dumps(kept))
        except OSError:
            _LOGGER.exception("cannot save the chosen environment")

    def _files_changed(self, paths: set[str]) -> None:
        if platformio_project.FILE in paths or paths.intersection(self._made_of):
            self._say_board()
        if any(_is_test_source(path) for path in paths):
            self._read_tests()
            self._core.post(self._core.workspace.tell_model)

    def _read_tests(self) -> None:
        """The tests of the sources below test/, read without running anything."""
        self._written = [
            test
            for path in self._core.workspace.files()
            if _is_test_source(path) and platformio_tests.suite_of(path)
            for test in platformio_tests.written_in(path, self._core.runner.read_text(self._root / path) or "")
        ]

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
        return [] if environment is None else self._for_name(environment.name)

    def _for_name(self, name: str) -> list[str]:
        _check_name(name)
        return ["--environment", name]

    def _compiledb(self) -> list[str]:
        """`pio run --target compiledb` for the chosen environment: how each file is compiled, asked after a build."""
        return [self._program(), "run", *self._for_environment(), "--target", "compiledb"]

    def _ran(self, finished: Finished, argv: list[str], started: float) -> RunResult:
        """What a build left: the compiler's messages as facts, and how full the chip is."""
        result = self._facts_of(finished, argv, started)
        if finished.exit_code == 0:
            self._full = platformio_project.usage(finished.lines)
            self._say_board()
        return dataclasses.replace(result, note=self._full if finished.exit_code == 0 else "")

    def _facts_of(self, finished: Finished, argv: list[str], started: float) -> RunResult:
        """The compiler's messages of a run as facts, and its counts; the note is the caller's."""
        found = self._found(finished)
        self._replace_facts(BUILD_SOURCE, found)
        if not finished.cancelled:
            self._core.facts.record(BUILD_SOURCE, found, commit=self._core.commit(), ok=finished.exit_code == 0, seconds=time.monotonic() - started)
        severities = [fact.data["severity"] for fact in found]
        return result_of(finished, command=" ".join(argv), errors=severities.count("error"), warnings=severities.count("warning"))

    def _found(self, finished: Finished) -> list[Fact]:
        """What the compiler says; the warnings below .pio/ are the libraries', not the user's."""
        found = diagnostics(finished.lines, self._root, self._root)
        return [fact for fact in found if fact.data["severity"] == "error" or ".pio" not in pathlib.PurePath(fact.location.path).parts]

    # Testing

    def test(self, names: list[str] | None = None) -> RunResult:
        """Run the tests on this computer, all of them or only the suites `names` are in; their results become facts.
        A test runs its whole suite, and all the results of that suite are kept. Never on a board: a test would
        replace its program, so pio is told not to write there, whatever this file's own words mean to it."""
        self._check_trusted()
        environment = self._test_environment()
        suites = self._suites_of(names or [])
        with tempfile.TemporaryDirectory(prefix="candide-platformio-") as folder:
            report = pathlib.Path(folder) / "tests.json"
            argv = [
                self._program(), "test", *self._for_name(environment.name), "--without-uploading", "--json-output-path", str(report),
                *([word for suite in suites for word in ("--filter", suite)]),
            ]
            started = time.monotonic()
            finished = self._jobs.run(_FOLDER, argv, self._root, cancellable=True, env=_NO_ANSI)
            result = self._facts_of(finished, argv, started)
            if finished.cancelled:
                return result
            results = tuple(platformio_tests.results_of(_report_of(self._core.runner.read_text(report)), environment.name, self._written, self._root))
            self._results = results
            self._note_met(results, not names)
            ended = self._keep_tests(self.model(), finished, not names)
            self._core.post(self._core.workspace.tell_model)
            return dataclasses.replace(result, **ended)

    def test_one(self, name: str) -> RunResult:
        """Run one test: its whole suite runs, and all the results of that suite are kept."""
        return self.test([name])

    def _test_environment(self) -> Environment:
        """The environment the tests run in: the chosen one when its platform is native, else the first native one."""
        chosen = self._current_environment()
        if chosen is not None and chosen.platform == "native":
            return chosen
        native = next((each for each in self._there() if each.platform == "native"), None)
        if native is None:
            raise PlatformioError("The tests run on this computer: platformio.ini needs an environment with platform = native")
        return native

    def _suites_of(self, names: list[str]) -> list[str]:
        """The suites that `names` (tests, files or folders of `platformio.tests`) are in, each once."""
        suites: list[str] = []
        for name in names:
            found = sorted({test.suite for test in self._written if _means(test, name)})
            if not found and (met := self._met.get(name)) is not None:
                found = [platformio_tests.suite_of(met.path) or name]
            if not found:
                raise PlatformioError(f"no test named {name!r}")
            suites.extend(suite for suite in found if suite not in suites)
        for suite in suites:
            _check_suite(suite)
        return suites

    def _note_met(self, results: tuple[TestResult, ...], complete: bool) -> None:
        """The tests only a run tells of: a suite that crashed or did not compile, a case not read from the sources."""
        written = {test.id for test in self._written}
        met = {} if complete else dict(self._met)
        for result in results:
            if result.name not in written:
                path, line = result.written_at or ("", 0)
                met[result.name] = Test(result.name, (), path, line)
        self._met = met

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


def _check_name(name: str) -> None:
    """A name pio cannot be passed is refused."""
    if not _NAME.fullmatch(name) or name.startswith("-"):
        raise PlatformioError(f"{name!r} is no name to pass to pio: letters, digits, ., _ and -, not starting with -")


def _check_suite(suite: str) -> None:
    """A suite name pio cannot be passed is refused: it is a path below test/, and must not look like an option."""
    if not _SUITE_NAME.fullmatch(suite) or suite.startswith("-") or ".." in suite.split("/"):
        raise PlatformioError(f"{suite!r} is no suite to pass to pio: letters, digits, ., _, / and -, not starting with -")


def _is_test_source(path: str) -> bool:
    return path.startswith("test/") and pathlib.PurePosixPath(path).suffix.lower() in _SOURCES


def _means(test: platformio_tests.Written, name: str) -> bool:
    """Whether `name` (a test, a file or a folder of `platformio.tests`) means this test."""
    return name in (test.id, test.path, test.suite) or test.id.startswith(f"{name}::") or test.path.startswith(f"{name}/")


def _report_of(text: str | None) -> object:
    """The JSON a run wrote to its report file; None when there is none, or it is not JSON."""
    if text is None:
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _typed(environment: str, suite: str) -> str:
    """What a user types to run the suite; "" when the tests cannot run on this computer."""
    return f"pio test --environment {shlex.quote(environment)} --filter {shlex.quote(suite)}" if environment else ""
