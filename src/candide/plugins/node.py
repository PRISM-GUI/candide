"""JavaScript and TypeScript projects: the scripts of package.json, run by the package manager the project is for, and its
tests one by one where vitest, jest, mocha or node itself runs them. A project may have several packages, in folders below: each runs
in its own. The one build folder is the project's own."""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import re
import shlex
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping

from candide.core import npm, programs, tools
from candide.core.ansi import OWN_COLOURS
from candide.core.by_files import ByFiles
from candide.core.facts import Fact
from candide.core.files import read_json
from candide.core.js_moves import JS_SUFFIXES
from candide.core.setup import Check, OwnCommand
from candide.core.workspace import BuildFolder
from candide.plugins import node_messages, node_tests
from candide.plugins.build_model import SCRIPT, BuildModel, Target, Test, TestResult
from candide.plugins.compiler_output import diagnostics
from candide.plugins.below import folders_with, typed_in
from candide.plugins.make import is_mostly_c
from candide.plugins.coverage_model import Counted, Lines, from_lcov, only_code, together
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.pnpm_scripts import held_back
from candide.plugins.node_project import FILE, LOCKS, PNPM, NodeProject, folders_up, lacks_packages, packages_in, variables_of, with_tests, words_run
from candide.plugins.node_scripts import manager_of, scripts_beside, scripts_of
from candide.plugins.node_tests import JEST, MOCHA, NODE, REACT, VITEST, Framework, Written, of_script_in
from candide.plugins.toolchain import ToolchainPlugin, ToolError, commands_of

_OTHERS = ("meson.build", "CMakeLists.txt", "fpga.toml", "Cargo.toml", "go.mod", "go.work")
_OF_PYTHON = ("pyproject.toml", "setup.py")
_BUILDING = ("build", "compile")  # the names of the script that does it, the usual one first
_REPORTER = pathlib.Path(__file__).with_name("node_reporter.mjs")
_MOCHA_REPORTER = pathlib.Path(__file__).with_name("mocha_reporter.cjs")
_OF_NODE = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".vue", ".svelte", ".css", ".html")
_GO, _CARGO = "go.mod", "Cargo.toml"
_MOST_BYTES = 1_000_000  # of a package.json
_REPORT = "report"  # the file a run of the tests leaves
_COUNTS, _LCOV = "lines", "lcov.info"  # the folder where it says which lines ran, and the file there
_COUNTERS = ("@vitest/coverage-v8", "@vitest/coverage-istanbul")  # vitest has none of its own
_NOT_COUNTED = "no coverage: only vitest, jest and node --test tell which lines ran"
_NOT_COUNTED_MOCHA = "no coverage: mocha does not tell which lines ran"
# In one process, where a test may wait at a breakpoint for as long as it takes.
_IN_BAND = ["--runInBand", f"--testTimeout={2**31 - 1}"]
_IN_DEBUGGER = {
    VITEST: ["--no-file-parallelism", "--testTimeout=0", "--hookTimeout=0"], JEST: _IN_BAND, REACT: [*_IN_BAND, "--watchAll=false"],
    MOCHA: ["--timeout", "0", "--no-parallel"],
}
_LONGEST_PATTERN = 20_000  # letters: Windows refuses a command of 32 767
_CHOSEN_BY = {VITEST: ["run"], JEST: ["--runTestsByPath"], REACT: ["test", "--runTestsByPath"], MOCHA: []}  # before the files to run


@dataclasses.dataclass(frozen=True)
class Tested:
    """What the tests of one package did."""

    run: RunResult
    results: tuple[TestResult, ...]
    lines: Lines | None = None  # when they were counted
    uncounted: str = ""  # why they were not


class NodeBuild:
    name = "node"

    def __init__(self, root: pathlib.Path):
        self.root = root

    def folders(self) -> list[BuildFolder]:
        return [BuildFolder(self.root, "node", None, [])]


class ScriptMessages:
    """What a script prints, shown as it is. `folder`: where it runs."""

    compiled = True

    def __init__(self, root: pathlib.Path, folder: pathlib.Path):
        self._root, self._folder = root, folder

    def read(self, line: str) -> list[str]:
        return [line]

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        return [*diagnostics(text, self._folder, self._root), *node_messages.facts(text, self._folder, self._root)]


class NodePlugin(ToolchainPlugin):
    title = "Node"
    file = FILE

    def __init__(self, core):
        self.packages: list[NodeProject] = []  # that of the project's own folder first
        self._tested: dict[str, NodeProject] = {}  # by folder, those that have tests of their own
        self._lacking: list[NodeProject] = []  # one for each folder where packages are to be installed
        self._not_installed: set[str] = set()  # the folders where installing them failed: some may be there
        self._held_back: dict[str, tuple[NodeProject, tuple[str, ...]]] = {}  # by the folder they are installed in, the packages whose scripts did not run
        self._sources: dict[str, Written] = {}  # by id, those of the sources and those a run told of
        self._made = tempfile.TemporaryDirectory(prefix="candide-node-", ignore_cleanup_errors=True)
        super().__init__(core, NodeBuild(core.workspace.root))
        core.tool_checks.append(self._tool_checks)
        core.commands.command("node.allow_scripts", always_asks=True)(self.allow_scripts)

    def _commands(self):
        return {
            **super()._commands(), "install": (self.install, True), "install_manager": (self.install_manager, True), "lacks": (self.lacks, False),
            "held_back": (self.held_back, False),
            "test_command": (self.test_command, False), "test_reported": (self.test_reported, False),
        }

    # The project

    def _matters(self, path: str) -> bool:
        name = pathlib.PurePath(path)
        return name.suffix in JS_SUFFIXES or name.name in (FILE, PNPM, *LOCKS)

    def _ask(self) -> None:
        self.packages = packages_in(self._root, self._core.workspace.files(), self._core.runner.read_text)
        self._tested = {package.folder: package for package in with_tests(self.packages)}
        self._look_for_packages()

    def _look_for_packages(self) -> None:
        self._lacking = list({each.home: each for each in reversed(self.packages) if self._lacks_packages(each)}.values())[::-1]

    def _lacks_packages(self, package: NodeProject) -> bool:
        return package.home in self._not_installed or lacks_packages(package, self._root)

    def _read_tests(self) -> list[Test]:
        return [test for package in self._tested.values() for test in self._read_tests_of(package)]

    def _read_tests_of(self, package: NodeProject) -> list[Test]:
        framework, words = _framework(package)
        if framework is None:
            return [Test(of_script_in(package.file), (), package.file, package.line_of(package.test_script))]
        paths = [path for path in self._core.workspace.files() if self._package_of(path) is package]
        found = node_tests.read_tests(paths, framework, words, lambda path: self._core.runner.read_text(self._root / path), package.path_inside)
        self._sources |= {test.id: test for test in found}
        return [Test(test.id, (), test.path, test.line) for test in found]

    def _package_of(self, name: str) -> NodeProject | None:
        """The one a test or its file is of: the nearest above it."""
        folder = name.partition("::")[0].rpartition("/")[0]
        return next((self._tested[above] for above in folders_up(folder) if above in self._tested), None)

    def _folder(self, package: NodeProject) -> pathlib.Path:
        return self._root / package.folder

    def lacks(self) -> str:
        """The command that installs the packages package.json asks for, when there are none yet; "" else."""
        return ", ".join(f"{f'cd {shlex.quote(each.home)} && ' if each.home else ''}{each.manager} install" for each in self._lacking if self._can_install(each))

    def _can_install(self, package: NodeProject) -> bool:
        return package.manager in ("npm", *npm.MANAGERS) or npm.manager_of_project(package.manager, self._root, package.manager_version, home=package.home) is not None

    def install_manager(self) -> str:
        """Install the package manager that the project is for, pnpm, yarn or bun, for Candide alone: a yarn from 2 up, that version of it."""
        for asked in (missing := self._lacks_managers()):
            try:
                npm.install_manager(asked.manager, version=asked.manager_version)
            except tools.InstallError as error:
                raise ToolError(f"{asked.manager_named} is not installed: {error}") from error
        return f"installed {' and '.join(each.manager_named for each in missing)}" if missing else "it is there"

    def _lacks_managers(self) -> list[NodeProject]:
        """Those that Candide can install, one for each version of each the project asks for, that are not there."""
        missing = (each for each in self._asked_managers() if each.manager in npm.MANAGERS)
        gone = [each for each in missing if npm.manager_of_project(each.manager, self._root, each.manager_version, home=each.home) is None]
        return list({(each.manager, each.manager_version): each for each in gone}.values())

    def _asked_managers(self) -> list[NodeProject]:
        """One for each package manager the project asks for in one folder, with the version it asks for: two packages may ask for two yarns,
        and a folder of its own may name a `yarnPath` that another one does not."""
        return list({(each.manager_named, each.home): each for each in self.packages if each.manager != "npm"}.values())

    def _tool_checks(self) -> list[Check]:
        checks = [self._check_of(each, npm.manager_of_project(each.manager, self._root, each.manager_version, home=each.home)) for each in self._asked_managers()]
        return list({(each.title, each.found): each for each in checks}.values())  # several folders may have the same one

    def _check_of(self, asked: NodeProject, there: tuple[list[str], dict[str, str]] | None) -> Check:
        return Check(asked.manager_named, "Installs the project's packages and runs its scripts", there[0][-1] if there else "", needed=True, fix=OwnCommand("node.install_manager") if asked.manager in npm.MANAGERS else None)

    def install(self) -> RunResult:
        """Install the packages that package.json asks for (`npm install`, or that of the project's package manager, which is installed
        first when it is not there). It runs the packages' own scripts."""
        self._check_trusted()
        if self._lacks_managers():
            self.install_manager()
        done = _in_turn(self._install(each) for each in self._lacking or self.packages[:1] or [NodeProject()])
        self._look_for_packages()
        self._worker.submit(self._look)
        return done

    def _install(self, package: NodeProject) -> RunResult:
        done, finished = self._in_home(package, "install")
        names = held_back(finished.lines) if finished else ()
        self._still_held_back(package, names)
        (self._not_installed.discard if done.exit_code == 0 or names else self._not_installed.add)(package.home)
        if not names:
            return done
        return dataclasses.replace(done, exit_code=0, note=f"the install scripts of {', '.join(names)} did not run")

    def _in_home(self, package: NodeProject, *words: str) -> tuple[RunResult, Finished | None]:
        argv, env = self._manager(package)
        return self._plain_run([*argv, *words], env, self._root / package.home)

    def held_back(self) -> list[str]:
        """The packages that pnpm installed without running their own install scripts, as the project does not allow them yet: one that fetches or
        compiles a program does not work until they run."""
        return list(dict.fromkeys(name for _package, names in self._held_back.values() for name in names))

    def allow_scripts(self, packages: list[str]) -> RunResult:
        """Allow these packages, of those that node.held_back tells, to run their install scripts, and run them. pnpm notes it in the project's
        pnpm-workspace.yaml."""
        self._check_trusted()
        if not packages or (others := set(packages) - set(self.held_back())):
            raise ToolError(f"No install script of {', '.join(sorted(others))} waits to be allowed" if packages else "No package is named")
        waiting = list(self._held_back.values())
        return _in_turn(self._allow(package, asked) for package, names in waiting if (asked := [name for name in names if name in packages]))

    def _allow(self, package: NodeProject, asked: list[str]) -> RunResult:
        done = self._in_home(package, "approve-builds", *asked)[0]
        if done.exit_code == 0 and not done.cancelled:
            self._still_held_back(package, tuple(name for name in self._held_back[package.home][1] if name not in asked))
        return done

    def _still_held_back(self, package: NodeProject, names: tuple[str, ...]) -> None:
        if names:
            self._held_back[package.home] = package, names
        else:
            self._held_back.pop(package.home, None)

    # What the window and the agents read

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        return BuildModel(folder, targets=tuple(scripts_of(self.packages, self._root)), tests=tuple(map(self._with_typed, self._all_tests())), results=self._results.get(self._build.name, ()))

    def _with_typed(self, test: Test) -> Test:
        package = self._package_of(test.name)
        return dataclasses.replace(test, typed=typed_in(package.folder, node_tests.command_of, test.name)) if package and package.folder else test

    # Running

    def _manager(self, package: NodeProject) -> tuple[list[str], dict[str, str]]:
        return manager_of(package, self._root)

    def _said(self, argv: list[str]) -> str:
        """As the user would type it."""
        words = argv[2:] if argv[: len(npm.command())] == npm.command() else argv[1:]
        name = "npm" if words != argv[1:] else pathlib.PurePath(argv[0]).stem
        return " ".join([name, *(word.removeprefix(f"{self._root}/") for word in words)])

    def _run_script(self, package: NodeProject, name: str) -> RunResult:
        argv, env = self._manager(package)
        folder = self._folder(package)
        return self._run(lambda _folder: [*argv, "run", name], ScriptMessages(self._root, folder), whole=True, env=env, cwd=folder)[0]

    def build(self) -> RunResult:
        """Run the project's `build` script (`compile` when no package has one), or that of each of its packages when it has none itself; the errors a compiler prints
        become facts."""
        self._check_trusted()
        name = next((name for name in _BUILDING if any(package.command_of(name) for package in self.packages)), "")
        with_build = [package for package in self.packages if package.command_of(name)]
        if not with_build:
            raise ToolError(f"nothing to build: {FILE} has no script named build")
        return _in_turn(self._run_script(package, name) for package in (with_build[:1] if not with_build[0].folder else with_build))

    def build_target(self, target: str) -> RunResult:
        """Run a script of package.json to its end. An agent uses run.target."""
        self._check_trusted()
        self._check_asked([target])
        for package in self.packages:
            for name, _command, _line in package.scripts:
                if package.shown(name) == target:
                    return self._run_script(package, name)
        raise ToolError(f"{FILE} has no script named {target}")

    # Testing

    def test(self, names: list[str] | None = None, coverage: bool = False) -> RunResult:
        """Run the project's `test` script, or only the tests of `names` (a test, a group or a file of `node.tests`) with vitest,
        jest or node; their results become facts. `coverage`: also which lines they ran, as facts of kind "coverage"."""
        return self._test(names or [], coverage)

    def _test(self, names: list[str], coverage: bool = False) -> RunResult:
        self._check_trusted()
        chosen, started, done = self._known(names), time.time(), []
        with self._core.output.together("build"):
            for package, tests in self._by_package(chosen):
                tested = self._test_package(package, tests, coverage)
                if tested.run.cancelled or not tested.run.command:
                    return tested.run
                done.append(tested)
        lines = [tested.lines for tested in done if tested.lines is not None]
        counted = self._count(together(lines), started) if lines else Counted(said=next((tested.uncounted for tested in done if tested.uncounted), ""))
        return self._keep_results(tuple(result for tested in done for result in tested.results), [tested.run for tested in done], not names, counted)

    def _by_package(self, chosen: list[str]) -> list[tuple[NodeProject, list[str]]]:
        """Each package to test, with those of its tests that were chosen: none is all."""
        there = {test.name for test in self._all_tests() if self._package_of(test.name)}
        if unknown := [name for name in chosen if name not in there]:
            raise ToolError(f"no test named {unknown[0]!r}")
        if not self._tested:
            raise ToolError(f"{FILE} has no script named test")
        asked: dict[str, list[str]] = {}
        for name in chosen:
            asked.setdefault(self._package_of(name).folder, []).append(name)
        return [(package, asked.get(folder, [])) for folder, package in self._tested.items() if folder in asked or not chosen]

    def _test_package(self, package: NodeProject, names: list[str], coverage: bool) -> Tested:
        framework, words = _framework(package)
        if framework is None:
            return self._test_script(package, _NOT_COUNTED if coverage else "")
        report, counts = (pathlib.Path(self._made.name) / name for name in (_REPORT, _COUNTS))
        report.unlink(missing_ok=True)
        shutil.rmtree(counts, ignore_errors=True)
        counts.mkdir()
        lacks = self._counter_missing(package, framework) if coverage else ""
        counting = _counting(framework, counts) if coverage and not lacks else []
        if names or (counting and framework is NODE):  # node takes these flags from its own command only
            every = [test.name for test in self._all_tests() if self._package_of(test.name) is package]
            argv, env = self._these(package, framework, words, names or every, report, counting, os.environ)
        else:
            argv, env = self._every(package, framework, report, counting)
        result, ended = self._plain_run(argv, {**OWN_COLOURS, **env}, self._folder(package))
        if ended is None:
            return Tested(result, ())
        ran = [each for each in self._reported(package, framework, report) if each[0].result != "SKIP" or not names or each[0].name in names]
        self._sources |= {test.id: test for _result, test in ran}
        return Tested(result, tuple(result for result, _test in ran), self._lines_of(package, framework, counts) if counting and ran else None, lacks)

    def _lines_of(self, package: NodeProject, framework: Framework, counts: pathlib.Path) -> Lines:
        """By the files' whole paths."""
        read = self._core.runner.read_text
        lines = {os.path.normpath(self._folder(package) / name): of for name, of in from_lcov(read(counts / _LCOV) or "").items()}
        return only_code(lines, lambda path: read(pathlib.Path(path))) if framework is NODE else lines

    def _flags_known(self, package: NodeProject, framework: Framework, flags: list[str]) -> list[str]:
        """Those of the flags that the installed version knows: vitest stops at another one."""
        if framework is not VITEST or (folder := self._installed(package, framework.package)) is None:
            return flags
        said = read_json(folder / FILE, _MOST_BYTES, allow_symlink=False)
        return node_tests.known_to_vitest(flags, str(said.get("version", "")) if isinstance(said, dict) else "")

    def _counter_missing(self, package: NodeProject, framework: Framework) -> str:
        """Why the lines cannot be counted, "" when they can."""
        if framework is MOCHA:
            return _NOT_COUNTED_MOCHA
        if framework is not VITEST or any(self._installed(package, name) for name in _COUNTERS):
            return ""
        return f"no coverage: vitest needs {_COUNTERS[0]} ({package.manager} install -D {_COUNTERS[0]})"

    def _installed(self, package: NodeProject, name: str) -> pathlib.Path | None:
        """Where node finds it from the package's folder, not above the project's."""
        places = (self._root / folder / "node_modules" / name for folder in folders_up(package.folder))
        return next((place for place in places if place.is_dir()), None)

    def _test_script(self, package: NodeProject, uncounted: str) -> Tested:
        argv, env = self._manager(package)
        result, ended = self._plain_run([*argv, "run", package.test_script], {**OWN_COLOURS, **env}, self._folder(package))
        told = () if ended is None else (node_tests.of_script(of_script_in(package.file), result.exit_code == 0, ended.lines, result.seconds),)
        return Tested(result, told, uncounted=uncounted)

    def _every(self, package: NodeProject, framework: Framework, report: pathlib.Path, counting: list[str]) -> tuple[list[str], dict[str, str]]:
        """The script itself, for what it sets and starts first."""
        argv, env = self._manager(package)
        flags = [*self._flags_known(package, framework, _reporting(framework, report)), *counting]
        if framework is NODE and package.manager == "npm" and (told := _told_beside(package, report)):
            return [*argv, "exec", "--call", told], env
        between = ["--"] if package.manager == "npm" and flags else []
        return [*argv, "run", package.test_script, *between, *flags], env | _telling(framework, report, {})

    def _these(
        self, package: NodeProject, framework: Framework, words: list[str], chosen: list[str], report: pathlib.Path, counting: list[str],
        users: Mapping[str, str],
    ) -> tuple[list[str], dict[str, str]]:
        """With what the script asks of the framework; none of what it runs before. `users`: the variables its script may use."""
        node, *rest = self._choosing(package, framework, words, chosen)
        before, after = (counting, []) if framework is NODE else ([], counting)
        return [node, *before, *rest, *self._flags_known(package, framework, _reporting(framework, report)), *after], _telling(framework, report, variables_of(package, package.test_script, users))

    def _choosing(self, package: NodeProject, framework: Framework, words: list[str], chosen: list[str]) -> list[str]:
        there = {test.name: test.path for test in self._all_tests()}
        tests = [self._sources[name] for name in chosen if name in self._sources]
        files = list(dict.fromkeys([*(test.path for test in tests), *(name for name in chosen if "::" not in name)]))
        whole = {name for name, path in there.items() if path in files} <= set(chosen)
        pattern = self._chosen_pattern(framework, tests, whole)
        inside = map(package.path_inside, files)
        node, options = programs.find("node", outside=[self._root]) or npm.node(), framework.options_in(words)
        if framework is NODE:
            by_name = [f"--test-name-pattern=/{pattern}/"] if pattern else []
            return [node, *options, *by_name, *inside]
        flag = "-g" if framework is MOCHA else "-t"
        by_name = [flag, pattern] if pattern else []
        return [node, str(self._program(package, framework)), *_CHOSEN_BY[framework], *inside, *options, *by_name]

    def _chosen_pattern(self, framework: Framework, tests: list[Written], whole: bool) -> str:
        """The regular expression that keeps the tests a run was asked for; "" when it runs them all."""
        if framework is MOCHA:  # what its `.mocharc` adds to the files it is given runs too, unless told which tests
            pattern = node_tests.pattern_of(tests) if tests else ""
            return "" if whole and len(pattern) > _LONGEST_PATTERN else pattern
        return "" if whole or not tests else node_tests.pattern_of(tests, own_names=framework is NODE)

    def test_command(self, name: str) -> Target:
        """What runs one test for the debugger: the command, its folder and its variables."""
        self._check_trusted()
        [(package, _names)] = self._by_package([name])
        framework, words = _framework(package)
        if framework is None:
            argv, env = self._manager(package)
            argv = [*argv, "run", package.test_script]
        else:
            waiting = self._flags_known(package, framework, _IN_DEBUGGER.get(framework, []))
            argv, env = [*self._choosing(package, framework, words, [name]), *waiting], variables_of(package, package.test_script, _harmless())
        return Target(name, SCRIPT, name, (), folder=str(self._folder(package)), command=tuple(argv), environment=tuple(env.items()))

    def test_reported(self, name: str, report: str) -> Target:
        """What runs one test alone with its results in `report`, for the search of the commit that broke it."""
        self._check_trusted()
        [(package, _names)] = self._by_package([name])
        framework, words = _framework(package)
        if framework is None:
            raise ToolError(f"only {FILE} knows how it runs them: Candide cannot run one of its package's tests alone")
        argv, env = self._these(package, framework, words, [name], pathlib.Path(report), [], _harmless())
        return Target(name, SCRIPT, name, (), folder=str(self._folder(package)), command=tuple(argv), environment=tuple(env.items()))

    def _program(self, package: NodeProject, framework: Framework) -> pathlib.Path:
        folder = self._installed(package, framework.package) or self._folder(package) / "node_modules" / framework.package
        try:
            entry = json.loads((folder / FILE).read_text(encoding="utf-8"))["bin"]
        except (OSError, ValueError, KeyError):
            raise ToolError(f"{framework.package} is not installed: {package.manager} install brings it") from None
        return folder / (entry[framework.name] if isinstance(entry, dict) else entry)

    def _reported(self, package: NodeProject, framework: Framework, report: pathlib.Path):
        """What each test did; nothing when the framework did not start."""
        text = self._core.runner.read_text(report)
        if not text:
            return []
        ran = node_tests.of_events(text.splitlines(), self._root, self._folder(package)) if framework is NODE else node_tests.of_report(text, self._root)
        written = [self._sources[test.name] for test in self._written if test.name in self._sources]
        return list(node_tests.results_of(ran, written))

    def _note_met(self, results, complete: bool) -> None:
        """A file that did not load stands for its tests until one of them runs."""
        super()._note_met(results, complete)
        loaded = {result.name.partition("::")[0] for result in results if "::" in result.name}
        self._met = {name: test for name, test in self._met.items() if name not in loaded}


def _framework(package: NodeProject) -> tuple[Framework | None, list[str]]:
    words = node_tests.as_node(words_run(package, package.test_script))
    return node_tests.framework_of(words), words


_SETS_OPTIONS, _KEEPS_OPTIONS = re.compile(r"\bNODE_OPTIONS="), re.compile(r"\$\{?NODE_OPTIONS\b")
_NODE_TESTS = re.compile(r"(?:^|(?<=\s))node(?=\s(?:[^\s&|;]+\s){0,20}--test(?:\s|$))")
_REPORTING_NODE = ("--test-reporter=spec", "--test-reporter-destination=stdout", f"--test-reporter={_REPORTER.as_uri()}")


def _harmless() -> dict[str, str]:
    """The user's variables that a command's answer may show: agents read it without being allowed to, and a script may name a secret."""
    return {name: value for name, value in os.environ.items() if name in ("NODE_OPTIONS", "NODE_PATH")}


def _in_turn(runs: Iterable[RunResult]) -> RunResult:
    """Up to the first that fails."""
    done = []
    for run in runs:
        done.append(run)
        if run.exit_code or run.cancelled:
            break
    return dataclasses.replace(
        done[-1], command=commands_of(done), seconds=sum(run.seconds for run in done),
        errors=sum(run.errors for run in done), warnings=sum(run.warnings for run in done),
    )


def _reporting(framework: Framework, report: pathlib.Path) -> list[str]:
    """The flags that have it leave its results in `report`, and print as usual."""
    of_jest = ["--json", f"--outputFile={report}", "--testLocationInResults", "--watchAll=false"]
    of_mocha = ["--reporter", str(_MOCHA_REPORTER), "--reporter-option", f"output={report}"]
    return {
        VITEST: ["--reporter=default", "--reporter=json", f"--outputFile.json={report}", "--includeTaskLocation"],
        JEST: of_jest,
        REACT: of_jest,
        MOCHA: of_mocha,
    }.get(framework, [])


def _counting(framework: Framework, folder: pathlib.Path) -> list[str]:
    """The flags that have it write in `folder` which lines ran."""
    of_jest = ["--coverage", "--coverageReporters=lcovonly", f"--coverageDirectory={folder}"]
    return {
        VITEST: ["--coverage.enabled", "--coverage.reportOnFailure", "--coverage.reporter=lcovonly", f"--coverage.reportsDirectory={folder}"],
        JEST: of_jest,
        REACT: of_jest,
        NODE: ["--experimental-test-coverage", "--test-reporter=lcov", f"--test-reporter-destination={folder / _LCOV}"],
        MOCHA: [],
    }[framework]


def _telling(framework: Framework, report: pathlib.Path, given: Mapping[str, str]) -> dict[str, str]:
    """The same for `node --test`, which its script may start through others. `given`: the variables the script sets itself."""
    if framework is not NODE:
        return dict(given)
    said = (*filter(None, [given.get("NODE_OPTIONS")]), *_REPORTING_NODE, f'--test-reporter-destination="{report.as_posix()}"')
    return {**given, "NODE_OPTIONS": " ".join(said)}


def _told_beside(package: NodeProject, report: pathlib.Path) -> str:
    """A script that sets NODE_OPTIONS itself, `NODE_OPTIONS=--import=tsx node --test`, with the reporter as flags of node, for a POSIX shell; "" when
    there is another way."""
    script = package.command_of(package.test_script)
    apart = f"pre{package.test_script}", f"post{package.test_script}"  # which npm runs with the script alone
    if os.name == "nt" or not _SETS_OPTIONS.search(script) or _KEEPS_OPTIONS.search(script) or any(map(package.command_of, apart)):
        return ""
    flags = shlex.join([*_REPORTING_NODE, f"--test-reporter-destination={report}"])
    told, times = _NODE_TESTS.subn(lambda node: f"{node[0]} {flags}", script, count=1)
    return told if times else ""


def is_node_project(root: pathlib.Path) -> bool:
    """Its own, or those of folders below when the project's own says nothing of what builds it."""
    if any((root / other).is_file() for other in _OTHERS):
        return False
    if (root / FILE).is_file() and any((root / other).is_file() for other in _OF_PYTHON) and not _builds(root / FILE):
        return False
    return (root / FILE).is_file() or (not any(folders_with(other, root) for other in (_GO, _CARGO)) and any(_has_scripts(root / folder / FILE) for folder in folders_with(FILE, root)))


def _builds(manifest: pathlib.Path) -> bool:
    """Beside a Python project, a package.json is often there for a formatter or for the tests of a page alone."""
    return not {"build", "dev", "start"}.isdisjoint(_scripts_of(manifest))


def _has_scripts(manifest: pathlib.Path) -> bool:
    return bool(_scripts_of(manifest))


def _scripts_of(manifest: pathlib.Path) -> dict:
    said = read_json(manifest, _MOST_BYTES, allow_symlink=False)
    scripts = said.get("scripts") if isinstance(said, dict) else None
    return scripts if isinstance(scripts, dict) else {}


def _is_project(core) -> bool:
    """Else another build system's, which may have scripts."""
    root = core.workspace.root
    return is_node_project(root) and ((root / FILE).is_file() or not is_mostly_c(root, core.workspace.files(), _OF_NODE))


def _start(core, is_project: bool) -> Callable[[], None]:
    if is_project:
        return NodePlugin(core).stop
    core.scripts_beside = lambda: scripts_beside(core.workspace, core.runner.read_text)
    core.commands.command("node.scripts")(lambda: _names_of(core))
    return lambda: setattr(core, "scripts_beside", list)


activate = ByFiles(_is_project, _start, (FILE,))


def _names_of(core) -> list[str]:
    """The scripts of the package.json files of a project that something else builds: run.target runs one."""
    return [script.name for script in core.scripts_beside()]
