"""JavaScript and TypeScript projects: the scripts of package.json, run by the package manager the project is for, and its
tests one by one where vitest, jest or node itself runs them. Its one build folder is the project's own."""

from __future__ import annotations

import json
import pathlib
import shutil
import tempfile
import time
from collections.abc import Callable

from candide.core import npm, programs
from candide.core.facts import Fact
from candide.core.js_moves import JS_SUFFIXES
from candide.core.workspace import BuildFolder
from candide.plugins import node_tests
from candide.plugins.build_model import SCRIPT, BuildModel, Target, Test
from candide.plugins.compiler_output import diagnostics
from candide.plugins.coverage_model import Counted, from_lcov, only_code
from candide.plugins.meson_jobs import RunResult
from candide.plugins.node_project import FILE, LOCKS, NodeProject, lacks_packages, project_of, words_run
from candide.plugins.node_tests import JEST, NODE, OF_SCRIPT, VITEST, Framework, Written
from candide.plugins.toolchain import ToolchainPlugin, ToolError

_OTHERS = ("meson.build", "CMakeLists.txt", "fpga.toml", "Cargo.toml", "go.mod", "go.work")
_REPORTER = pathlib.Path(__file__).with_name("node_reporter.mjs")
_REPORT = "report"  # the file a run of the tests leaves
_COUNTS, _LCOV = "lines", "lcov.info"  # the folder where it says which lines ran, and the file there
_COUNTERS = ("@vitest/coverage-v8", "@vitest/coverage-istanbul")  # vitest has none of its own
_NOT_COUNTED = "no coverage: only vitest, jest and node --test tell which lines ran"
# In one process, where a test may wait at a breakpoint for as long as it takes.
_IN_DEBUGGER = {VITEST: ["--no-file-parallelism", "--testTimeout=0", "--hookTimeout=0"], JEST: ["--runInBand", f"--testTimeout={2**31 - 1}"]}


class NodeBuild:
    name = "node"

    def __init__(self, root: pathlib.Path):
        self.root = root

    def folders(self) -> list[BuildFolder]:
        return [BuildFolder(self.root, "node", None, [])]


class ScriptMessages:
    """What a script prints, shown as it is: tsc's errors are among those a compiler's are read as."""

    compiled = True

    def __init__(self, root: pathlib.Path):
        self._root = root

    def read(self, line: str) -> list[str]:
        return [line]

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        return diagnostics(text, self._root, self._root)


class NodePlugin(ToolchainPlugin):
    title = "Node"
    file = FILE

    def __init__(self, core):
        self.project = NodeProject()
        self.lacks_packages = False
        self._sources: dict[str, Written] = {}  # by id, those of the sources and those a run told of
        self._made = tempfile.TemporaryDirectory(prefix="candide-node-", ignore_cleanup_errors=True)
        super().__init__(core, NodeBuild(core.workspace.root))

    def _commands(self):
        return {**super()._commands(), "install": (self.install, True), "lacks": (self.lacks, False), "test_command": (self.test_command, False)}

    # The project

    def _matters(self, path: str) -> bool:
        name = pathlib.PurePath(path)
        return name.suffix in JS_SUFFIXES or name.name == FILE or path in LOCKS

    def _ask(self) -> None:
        text = self._core.runner.read_text(self._root / FILE)
        if text is not None:
            self.project = project_of(text, {file for file in LOCKS if (self._root / file).is_file()})
        self.lacks_packages = lacks_packages(self.project, self._root)

    def _read_tests(self) -> list[Test]:
        framework, words = self._framework()
        if framework is None:
            return [Test(OF_SCRIPT, (), FILE, self.project.line_of("test"))] if self.project.command_of("test") else []
        found = node_tests.read_tests(self._core.workspace.files(), framework, words, lambda path: self._core.runner.read_text(self._root / path))
        self._sources |= {test.id: test for test in found}
        return [Test(test.id, (), test.path, test.line) for test in found]

    def _framework(self) -> tuple[Framework | None, list[str]]:
        words = words_run(self.project, "test")
        return node_tests.framework_of(words), words

    def lacks(self) -> str:
        """The command that installs the packages package.json asks for, when there are none yet; "" else."""
        return f"{self.project.manager} install" if self.lacks_packages else ""

    def install(self) -> RunResult:
        """Install the packages that package.json asks for (`npm install`, or that of the project's package manager). It runs
        the packages' own scripts."""
        argv, env = self._manager()
        installed, _ended = self._plain_run([*argv, "install"], env)
        self.lacks_packages = lacks_packages(self.project, self._root)
        self._worker.submit(self._look)
        return installed

    # What the window and the agents read

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        try:
            argv, env = self._manager()
        except ToolError:  # said when it is run
            argv, env = [self.project.manager], {}
        started = {"folder": str(self._root), "environment": tuple(env.items())}
        given = ("--",) if self.project.manager == "npm" else ()  # else an option the user gives a script is taken for npm's
        scripts = tuple(Target(name, SCRIPT, name, (), command=(*argv, "run", name, *given), **started) for name, _command, _line in self.project.scripts)
        return BuildModel(folder, targets=scripts, tests=tuple(self._all_tests()), results=self._results.get(self._build.name, ()))

    # Running

    def _manager(self) -> tuple[list[str], dict[str, str]]:
        """The project's package manager, and what is set for it."""
        name = self.project.manager
        if name == "npm":
            return npm.of_project(self._root)
        if (found := programs.find(name, outside=[self._root])) is None:
            raise ToolError(f"this project is for {name}, which is not installed")
        return [found], {}

    def _said(self, argv: list[str]) -> str:
        """As the user would type it."""
        words = argv[2:] if argv[: len(npm.command())] == npm.command() else argv[1:]
        name = "npm" if words != argv[1:] else pathlib.PurePath(argv[0]).stem
        return " ".join([name, *(word.removeprefix(f"{self._root}/") for word in words)])

    def _run_script(self, name: str) -> RunResult:
        if not self.project.command_of(name):
            raise ToolError(f"{FILE} has no script named {name}")
        argv, env = self._manager()
        return self._run(lambda _folder: [*argv, "run", name], ScriptMessages(self._root), whole=True, env=env)[0]

    def build(self) -> RunResult:
        """Run the project's `build` script; the errors a compiler prints become facts."""
        self._check_trusted()
        return self._run_script("build")

    def build_target(self, target: str) -> RunResult:
        """Run a script of package.json to its end. An agent uses run.target."""
        self._check_trusted()
        self._check_asked([target])
        return self._run_script(target)

    # Testing

    def test(self, names: list[str] | None = None, coverage: bool = False) -> RunResult:
        """Run the project's `test` script, or only the tests of `names` (a test, a group or a file of `node.tests`) with vitest,
        jest or node; their results become facts. `coverage`: also which lines they ran, as facts of kind "coverage"."""
        return self._test(names or [], coverage)

    def _test(self, names: list[str], coverage: bool = False) -> RunResult:
        self._check_trusted()
        framework, words = self._framework()
        if framework is None:
            return self._test_script(Counted(said=_NOT_COUNTED) if coverage else Counted())
        report, counts = (pathlib.Path(self._made.name) / name for name in (_REPORT, _COUNTS))
        report.unlink(missing_ok=True)
        shutil.rmtree(counts, ignore_errors=True)
        counts.mkdir()
        lacks = self._counter_missing(framework) if coverage else ""
        counting = _counting(framework, counts) if coverage and not lacks else []
        chosen, started = self._known(names), time.time()
        if names or (counting and framework is NODE):  # node takes these flags from its own command only
            argv, env = self._these(framework, words, chosen or [test.name for test in self._all_tests()], report, counting)
        else:
            argv, env = self._every(framework, report, counting)
        result, ended = self._plain_run(argv, env)
        if ended is None:
            return result
        ran = [each for each in self._reported(framework, report) if each[0].result != "SKIP" or not names or each[0].name in chosen]
        self._sources |= {test.id: test for _result, test in ran}
        lines = self._lines_of(framework, counts, started) if counting and ran else Counted(said=lacks)
        return self._keep_results(tuple(result for result, _test in ran), [result], not names, lines)

    def _lines_of(self, framework: Framework, counts: pathlib.Path, started: float) -> Counted:
        read = self._core.runner.read_text
        lines = from_lcov(read(counts / _LCOV) or "")
        return self._count(only_code(lines, lambda path: read(self._root / path)) if framework is NODE else lines, started)

    def _counter_missing(self, framework: Framework) -> str:
        """Why the lines cannot be counted, "" when they can."""
        if framework is not VITEST or any((self._root / "node_modules" / name).is_dir() for name in _COUNTERS):
            return ""
        return f"no coverage: vitest needs {_COUNTERS[0]} ({self.project.manager} install -D {_COUNTERS[0]})"

    def _test_script(self, lines: Counted) -> RunResult:
        if not self.project.command_of("test"):
            raise ToolError(f"{FILE} has no script named test")
        argv, env = self._manager()
        result, ended = self._plain_run([*argv, "run", "test"], env)
        if ended is None:
            return result
        return self._keep_results((node_tests.of_script(result.exit_code == 0, ended.lines, result.seconds),), [result], True, lines)

    def _every(self, framework: Framework, report: pathlib.Path, counting: list[str]) -> tuple[list[str], dict[str, str]]:
        """The script itself, for what it sets and starts first."""
        argv, env = self._manager()
        flags = [*_reporting(framework, report), *counting]
        between = ["--"] if self.project.manager == "npm" and flags else []
        return [*argv, "run", "test", *between, *flags], env | _telling(framework, report)

    def _these(
        self, framework: Framework, words: list[str], chosen: list[str], report: pathlib.Path, counting: list[str]
    ) -> tuple[list[str], dict[str, str]]:
        """With what the script asks of the framework; none of what it runs before."""
        node, *rest = self._choosing(framework, words, chosen)
        before, after = (counting, []) if framework is NODE else ([], counting)
        return [node, *before, *rest, *_reporting(framework, report), *after], _telling(framework, report)

    def _choosing(self, framework: Framework, words: list[str], chosen: list[str]) -> list[str]:
        there = {test.name: test.path for test in self._all_tests()}
        if unknown := [name for name in chosen if name not in there]:
            raise ToolError(f"no test named {unknown[0]!r}")
        tests = [self._sources[name] for name in chosen if name in self._sources]
        files = list(dict.fromkeys([*(test.path for test in tests), *(name for name in chosen if "::" not in name)]))
        whole = {name for name, path in there.items() if path in files} <= set(chosen)
        pattern = "" if whole or not tests else node_tests.pattern_of(tests, own_names=framework is NODE)
        node, options = programs.find("node", outside=[self._root]) or npm.node(), framework.options_in(words)
        if framework is NODE:
            by_name = [f"--test-name-pattern=/{pattern}/"] if pattern else []
            return [node, *options, *by_name, *files]
        by_name, start = (["-t", pattern] if pattern else []), ["run"] if framework is VITEST else ["--runTestsByPath"]
        return [node, str(self._program(framework)), *start, *files, *options, *by_name]

    def test_command(self, name: str) -> Target:
        """What runs one test for the debugger: the command, its folder and its variables."""
        self._check_trusted()
        framework, words = self._framework()
        if framework is None:
            argv, env = self._manager()
            argv = [*argv, "run", "test"]
        else:
            argv, env = [*self._choosing(framework, words, [name]), *_IN_DEBUGGER.get(framework, [])], {}
        return Target(name, SCRIPT, name, (), folder=str(self._root), command=tuple(argv), environment=tuple(env.items()))

    def _program(self, framework: Framework) -> pathlib.Path:
        folder = self._root / "node_modules" / framework.package
        try:
            entry = json.loads((folder / FILE).read_text(encoding="utf-8"))["bin"]
        except (OSError, ValueError, KeyError):
            raise ToolError(f"{framework.package} is not installed: {self.project.manager} install brings it") from None
        return folder / (entry[framework.name] if isinstance(entry, dict) else entry)

    def _reported(self, framework: Framework, report: pathlib.Path):
        """What each test did; nothing when the framework did not start."""
        text = self._core.runner.read_text(report)
        if not text:
            return []
        ran = node_tests.of_events(text.splitlines(), self._root) if framework is NODE else node_tests.of_report(text, self._root)
        written = [self._sources[test.name] for test in self._written if test.name in self._sources]
        return list(node_tests.results_of(ran, written))

    def _note_met(self, results, complete: bool) -> None:
        """A file that did not load stands for its tests until one of them runs."""
        super()._note_met(results, complete)
        loaded = {result.name.partition("::")[0] for result in results if "::" in result.name}
        self._met = {name: test for name, test in self._met.items() if name not in loaded}


def _reporting(framework: Framework, report: pathlib.Path) -> list[str]:
    """The flags that have it leave its results in `report`, and print as usual."""
    return {
        VITEST: ["--reporter=default", "--reporter=json", f"--outputFile.json={report}", "--includeTaskLocation"],
        JEST: ["--json", f"--outputFile={report}", "--testLocationInResults", "--watchAll=false"],
    }.get(framework, [])


def _counting(framework: Framework, folder: pathlib.Path) -> list[str]:
    """The flags that have it write in `folder` which lines ran."""
    return {
        VITEST: ["--coverage.enabled", "--coverage.reportOnFailure", "--coverage.reporter=lcovonly", f"--coverage.reportsDirectory={folder}"],
        JEST: ["--coverage", "--coverageReporters=lcovonly", f"--coverageDirectory={folder}"],
        NODE: ["--experimental-test-coverage", "--test-reporter=lcov", f"--test-reporter-destination={folder / _LCOV}"],
    }[framework]


def _telling(framework: Framework, report: pathlib.Path) -> dict[str, str]:
    """The same for `node --test`, which its script may start through others."""
    if framework is not NODE:
        return {}
    said = ("--test-reporter=spec", "--test-reporter-destination=stdout", f"--test-reporter={_REPORTER.as_uri()}", f'--test-reporter-destination="{report.as_posix()}"')
    return {"NODE_OPTIONS": " ".join(said)}


def is_node_project(root: pathlib.Path) -> bool:
    return (root / FILE).is_file() and not any((root / other).is_file() for other in _OTHERS)


def activate(core) -> Callable[[], None] | None:
    return NodePlugin(core).stop if is_node_project(core.workspace.root) else None
