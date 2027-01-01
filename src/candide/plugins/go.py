"""Go projects: built, checked, tested and told of by go, from the go.mod or the go.work of the project's folder. A module
in a folder below is worked on by itself, chosen as a build folder is. These are Candide's own: go keeps what it compiled in its
cache, and only the programs go there."""

from __future__ import annotations

import dataclasses
import os
import pathlib
import tempfile
import time
from collections import Counter
from collections.abc import Callable

from candide.core import programs
from candide.core.ansi import OWN_COLOURS
from candide.core.by_files import ByFiles
from candide.core.workspace import BuildFolder
from candide.plugins import go_tests
from candide.plugins.below import folders_with, typed_in
from candide.plugins.make import is_mostly_c
from candide.plugins.build_model import BuildModel, Target, Test
from candide.plugins.compiler_output import shown
from candide.plugins.coverage_model import Counted, from_go
from candide.plugins.go_messages import GoMessages
from candide.plugins.go_project import FIELDS, Package, packages_of, used_modules
from candide.plugins.go_races import WORDS
from candide.plugins.go_tests import Written
from candide.plugins.meson_jobs import RunResult
from candide.plugins.toolchain import CHECK_SOURCE, ToolchainPlugin, ToolError, commands_of

_MODULE, _WORK = "go.mod", "go.work"
_NODE = "package.json"
_OTHERS = ("meson.build", "CMakeLists.txt", "fpga.toml", "Cargo.toml")
_SUFFIX = ".exe" if os.name == "nt" else ""
_FOR_DEBUGGER = "-gcflags=all=-N -l"  # without it the debugger does not find most variables
_FOLDER = "go"
_LINES = "-coverprofile="
_RACES = "-race"


class GoBuild:
    name = "go"

    def __init__(self, root: pathlib.Path, folder: pathlib.Path):
        """`folder`: where the programs go."""
        self._root, self._folder = root, folder
        self.look()

    def look(self) -> None:
        """The modules there are, each by its folder from the project's: "" for the project's own, or for its go.work."""
        self.modules = modules_of(self._root)

    def folders(self) -> list[BuildFolder]:
        return [BuildFolder(self.folder_of(module), _shown(module), None, []) for module in self.modules]

    def module_of(self, active: BuildFolder | None) -> str:
        return next((module for module in self.modules if active is not None and _shown(module) == active.name), self.modules[0] if self.modules else "")

    def folder_of(self, module: str) -> pathlib.Path:
        return self._folder.with_name(f"{self._folder.name}-{module.replace('/', '%')}") if module else self._folder


class GoPlugin(ToolchainPlugin):
    title = "Go"
    env = {"GOTOOLCHAIN": "local"}  # go.mod may name another version: it is not downloaded unasked

    def __init__(self, core):
        self.packages: list[Package] = []
        self._everything = ["./..."]
        self._sources: dict[str, Written] = {}  # by id, those of the sources and those a run told of
        self._benchmarks: list[Written] = []  # of the files of tests, for the targets
        self._made = None if core.persist_dir else tempfile.TemporaryDirectory(prefix="candide-go-", ignore_cleanup_errors=True)
        self._looked: str | None = None  # the module that was asked about
        self._raced: set[str] = set()  # the tests that a race made fail, the last time they ran
        super().__init__(core, GoBuild(core.workspace.root, (core.persist_dir or pathlib.Path(self._made.name)) / _FOLDER))
        self._unwatch_build = core.workspace.observe_build(self._module_chosen)

    def stop(self) -> None:
        self._unwatch_build()
        super().stop()

    def _commands(self):
        return {
            **super()._commands(), "select": (self.select, True), "build_test": (self.build_test, True), "check": (self.check, True),
            "find_races": (self.find_races, True), "test_command": (self.test_command, False),
        }

    # The project

    @property
    def _module(self) -> str:
        """The one worked on."""
        return self._build.module_of(self._core.workspace.active_build)

    @property
    def _home(self) -> pathlib.Path:
        return self._root / self._module

    @property
    def _programs(self) -> pathlib.Path:
        return self._build.folder_of(self._module)

    @property
    def file(self) -> str:
        return shown(self._home / (_MODULE if (self._home / _MODULE).is_file() else _WORK), self._root)

    def select(self, name: str) -> str:
        """Work on the go module `name` of `go.folders` from now on: it is what is built, checked and tested."""
        return super().select(name)

    def _module_chosen(self, _folder: BuildFolder | None) -> None:
        if self._looked is not None and self._module != self._looked:
            self.packages, self._written, self._sources, self._met, self._benchmarks = [], [], {}, {}, []
            self._look_soon(0)

    def _go(self) -> str:
        return programs.find("go", outside=[self._root]) or "go"

    def _matters(self, path: str) -> bool:
        return path.endswith(".go") or pathlib.PurePath(path).name in (_MODULE, _WORK)

    def _ask(self) -> None:
        self._build.look()
        self._looked, self._everything, home = self._module, ["./..."], self._home
        looking = {**self.env, "GOPROXY": "off"}  # to look at a project downloads nothing
        if (home / _WORK).is_file():
            code, lines = self._answered([self._go(), "work", "edit", "-json"], looking, home)
            self._everything = [_pattern(module) for module in used_modules("\n".join(lines))] if code == 0 else self._everything
        code, lines = self._answered([self._go(), "list", "-e", FIELDS, *self._everything], looking, home)
        if code != 0:
            self._say(next((line for line in lines if line.startswith("go: ")), "cannot read the project"))
            return
        self.packages = [package for package in packages_of("\n".join(lines), self._core.runner.read_text) if package.folder.is_relative_to(self._root)]

    def _read_tests(self) -> list[Test]:
        found, self._benchmarks = go_tests.read_tests(self.packages, self._root, self._core.runner.read_text)
        self._sources |= {test.id: test for test in found}
        return [Test(test.id, (), test.path, test.line) for test in found]

    # What the window and the agents read

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        programs = [self._target(package, folder) for package in self.packages if package.program]
        return BuildModel(
            folder, targets=(*programs, *map(self._benchmark, self._benchmarks)),
            tests=tuple(self._with_program(test, folder) for test in self._all_tests()),
            results=self._results.get(_shown(self._module), ()), printed_from=self._home,
        )

    def _named(self) -> dict[str, Package]:
        """The programs by the name shown: go's, or the package's when several have it."""
        made = [package for package in self.packages if package.program]
        times = Counter(package.program for package in made)
        return {package.program if times[package.program] == 1 else package.name: package for package in made}

    def _target(self, package: Package, folder: pathlib.Path) -> Target:
        name = next(name for name, each in self._named().items() if each == package)
        source = shown(package.folder / package.main_file, self._root) if package.main_file else ""
        return Target(name, "executable", package.name, (str(_program_in(folder, name)),), source=source, folder=str(self._home))

    def _benchmark(self, written: Written) -> Target:
        """`BenchmarkJoin (geo)`: its folder, unless its package is the module's own."""
        package = self._folder_of(written.package)
        name = written.name if package == self._home else f"{written.name} ({shown(package, self._root)})"
        command = (self._go(), "test", "-run=^$", f"-bench=^{written.name}$", "-benchmem", _package_in(package, self._home))
        return Target(name, "benchmark", written.id, (), source=written.path, folder=str(self._home), command=command, line=written.line)

    def _with_program(self, test: Test, folder: pathlib.Path) -> Test:
        """Once it is built, the program of its package's tests."""
        source = self._sources[test.name]
        test = dataclasses.replace(test, typed=typed_in(self._module, go_tests.command_of, test.name))
        program = _tests_in(folder, source.package)
        if not program.is_file():
            return test
        command = (str(program), f"-test.run={go_tests.pattern_of([source.name])}", "-test.v")
        return dataclasses.replace(test, command=command, folder=str(self._folder_of(source.package)))

    def _folder_of(self, package: str) -> pathlib.Path:
        return next((each.folder for each in self.packages if each.name == package), self._root)

    # Building

    def _go_run(self, argv: list[str], messages: GoMessages | None = None, **how) -> RunResult:
        return self._run(lambda _folder: [self._go(), *argv], messages or GoMessages(self._root, folder=self._home), cwd=self._home, **how)[0]

    def build(self) -> RunResult:
        """Build every package with go; its errors become facts."""
        named = self._named()
        if any(name != package.program for name, package in named.items()):  # go would write one over the other, or none
            return self._built_apart(named)
        out = [f"-o={self._programs}{os.sep}"] if named else []
        return self._go_run(["build", "-v", *out, *self._everything], whole=True)

    def _built_apart(self, named: dict[str, Package]) -> RunResult:
        """One program at a time, each in a file of its own."""
        said = [self._go_run(["build", "-v", f"-o={_program_in(self._programs, name)}", package.name]) for name, package in named.items()]
        return RunResult(
            commands_of(said), next((each.exit_code for each in said if each.exit_code), 0), False,
            sum(each.seconds for each in said), sum(each.errors for each in said), sum(each.warnings for each in said),
        )

    def build_target(self, target: str, for_debugger: bool = False) -> RunResult:
        """Build one program of the project, or the one that runs a benchmark. `for_debugger`: without the optimizations that hide its variables."""
        flags = [_FOR_DEBUGGER] if for_debugger else []
        if benchmark := next((each for each in self._benchmarks if self._benchmark(each).name == target), None):
            return self._go_run(["test", "-c", *flags, f"-o={_tests_in(self._programs, benchmark.package)}", benchmark.package])
        if (package := self._named().get(target)) is None:
            raise ToolError(f"no program named {target!r}")
        return self._go_run(["build", "-v", *flags, f"-o={_program_in(self._programs, target)}", package.name])

    def build_test(self, name: str, for_debugger: bool = False) -> RunResult:
        """Build the program that runs a test, without running it."""
        package = self._source_of(name).package
        flags = [_FOR_DEBUGGER] if for_debugger else []
        return self._go_run(["test", "-c", *flags, f"-o={_tests_in(self._programs, package)}", package])

    def test_command(self, name: str) -> Target:
        """What runs one test alone, from the module's folder: the command, that folder and what is set for it."""
        self._check_trusted()
        return Target(
            name, "test", name, (), folder=str(self._home), command=(self._go(), "test", *_one(self._source_of(name))),
            environment=tuple(self.env.items()),
        )

    def check(self) -> RunResult:
        """Read the project with `go vet`; what it says shows in Problems, beside what the build says."""
        return self._go_run(["vet", *self._everything], GoMessages(self._root, "warning", self._home), source=CHECK_SOURCE)

    def _said(self, argv: list[str]) -> str:
        return " ".join(["go", *(word for word in argv[1:] if not word.startswith(("-o=", _LINES)))])

    # Testing

    def test(self, names: list[str] | None = None, coverage: bool = False) -> RunResult:
        """Run the tests with go, or only those of `names` (a test, a file or a folder of `go.tests`); their results become facts.
        `coverage`: also which lines they ran, as facts of kind "coverage"."""
        with tempfile.TemporaryDirectory(prefix="candide-coverage-") as folder:
            return self._test(names or [], pathlib.Path(folder) / "lines" if coverage else None)

    def find_races(self) -> RunResult:
        """Run all the tests with go's race detector: two goroutines that used the same memory at once, one of them writing,
        are problems on the line of the project, with where the other access was and where each goroutine was started."""
        return self._test([], races=True)

    def _test(self, names: list[str], report: pathlib.Path | None = None, races: bool = False) -> RunResult:
        """`report`: where go says which lines ran, when it is wanted. `races`: with go's race detector."""
        chosen = [self._source_of(name) for name in self._known(names)]
        races = races or any(test.id in self._raced for test in chosen)  # without the detector they pass, and nothing is repaired
        asked = _chosen(chosen) if names else self._everything
        counting = [f"{_LINES}{report}", f"-coverpkg={','.join(self._everything)}"] if report else []  # a test counts for every package
        messages, started = GoMessages(self._root, folder=self._home), time.time()
        result = self._go_run(["test", "-json", *([_RACES] if races else []), *counting, *asked], messages, env=OWN_COLOURS)
        if races and messages.no_races:
            raise ToolError(messages.no_races)
        if result.cancelled:
            return result
        written = [self._sources[test.name] for test in self._written]
        found = list(go_tests.results_of(messages.tests, written, {package.name: package.folder for package in self.packages}, self._root))
        self._sources |= {test.id: test for _result, test in found}
        lines = self._lines_of(report, started) if report and found else Counted()
        self._raced = self._raced - {test.id for _told, test in found} | {test.id for told, test in found if told.message == WORDS}
        return self._keep_results(tuple(told for told, _test in found), [result], not names, lines, watched=races)

    def _lines_of(self, report: pathlib.Path, started: float) -> Counted:
        folders = {package.name: package.folder for package in self.packages}

        def file_of(name: str) -> pathlib.Path | None:
            package, _, file = name.rpartition("/")
            return folders[package] / file if package in folders else None

        text_of = lambda name: self._core.runner.read_text(file) if (file := file_of(name)) else None  # noqa: E731
        lines = from_go(self._core.runner.read_text(report) or "", text_of)
        return self._count({shown(file, self._root): of for name, of in lines.items() if (file := file_of(name))}, started)

    def _source_of(self, name: str) -> Written:
        if (found := self._sources.get(name)) is None:
            raise ToolError(f"no test named {name!r}")
        return found


def _chosen(tests: list[Written]) -> list[str]:
    """What chooses those tests, and where they are: one expression of go's, and the packages they are in."""
    return [f"-run={go_tests.pattern_of(test.name for test in tests)}", *dict.fromkeys(test.package for test in tests)]


def _one(test: Written) -> list[str]:
    """What runs that test alone: go says each result on a line of its own, and no result of a run before is kept."""
    return ["-v", "-count=1", *_chosen([test])]


def modules_of(root: pathlib.Path) -> list[str]:
    """Those that a go.work puts together are one."""
    if (root / _WORK).is_file():
        return [""]
    works = folders_with(_WORK, root)
    alone = [folder for folder in folders_with(_MODULE, root) if not any(folder == work or folder.startswith(f"{work}/") for work in works)]
    return [*([""] if (root / _MODULE).is_file() else []), *sorted([*works, *alone])]


def _shown(module: str) -> str:
    return module if module not in ("", _FOLDER) else "./go" if module else _FOLDER


def _pattern(module: str) -> str:
    """All the packages of a module that go.work names by its folder."""
    folder = pathlib.PurePath(module).as_posix()
    return f"{folder}/..." if pathlib.PurePath(folder).is_absolute() or folder.startswith("..") else "./..." if folder == "." else f"./{folder}/..."


def _program_in(folder: pathlib.Path, name: str) -> pathlib.Path:
    return folder / f"{name.replace('/', '_')}{_SUFFIX}"


def _package_in(package: pathlib.Path, home: pathlib.Path) -> str:
    """The package as go's command names it from where it runs: `./geo`, or `.` at the module's top."""
    folder = shown(package, home)
    return "." if folder == "." else f"./{folder}"


def _tests_in(folder: pathlib.Path, package: str) -> pathlib.Path:
    return folder / f"{package.replace('/', '_')}.test{_SUFFIX}"


def _is_project(core) -> bool | None:
    root = core.workspace.root
    own = any((root / file).is_file() for file in (_MODULE, _WORK))
    others = any((root / other).is_file() for other in (_OTHERS if own else (*_OTHERS, _NODE)))
    if others or not modules_of(root) or (not own and is_mostly_c(root, core.workspace.files(), (".go",))):
        return None
    return True


activate = ByFiles(_is_project, lambda core, _wanted: GoPlugin(core).stop, (_MODULE, _WORK))
