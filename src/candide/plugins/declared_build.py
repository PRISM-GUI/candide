"""A build system that a file describes (`plugins/declared_builds.py`): its program is asked what the file says to ask, in the
project's folder, and only in a folder the user trusts. Not a line of code is written for one."""

from __future__ import annotations

import pathlib
import sys
import time

from candide.core import machine, programs
from candide.core.build_system import add, built_before
from candide.core.by_files import ByFiles
from candide.core.facts import Fact
from candide.core.setup import Check, Fix, Page, Typed
from candide.core.workspace import BuildFolder, written_at
from candide.plugins.build_model import GOAL, BuildModel, Target, Test
from candide.plugins.build_plugin import CHECK_SOURCE
from candide.plugins.chip_messages import build_diagnostics
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.declared_builds import DeclaredBuild, declared_builds, filled, kind_of, problems_in, project_of, results_in, target_names
from candide.plugins.meson_jobs import NOT_INSTALLED, RunResult
from candide.plugins.toolchain import ToolchainPlugin, ToolError

_READING = ("folders", "model", "tests", "cancel")  # the commands that run nothing
_AS_ITS_NAME = ("", ".bat", ".cmd")  # how a script is called on Windows: by its name, or by the name it has after a suffix


class _OneFolder:
    """One build folder: the project's own, which its program builds in."""

    def __init__(self, name: str, path: pathlib.Path):
        self.name, self.path = name, path

    def folders(self) -> list[BuildFolder]:
        return [BuildFolder(self.path, self.name, None, [])]


class _Output:
    """What a run printed: the lines the file's patterns tell of, beside the compilers' lines, which are always read."""

    compiled = True  # nothing is known of what it did, and a build that was asked for was worth a run

    def __init__(self, declared: DeclaredBuild, root: pathlib.Path):
        self._declared, self._root = declared, root

    def read(self, line: str) -> list[str]:
        return [line]

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        return _once([*build_diagnostics(text, self._root, self._root), *problems_in(self._declared, text, self._root, self._root)])


class DeclaredBuildPlugin(ToolchainPlugin):
    """A build system whose file says what to run."""

    def __init__(self, core, declared: DeclaredBuild):
        self._declared = declared
        self._targets: list[Target] = []
        super().__init__(core, _OneFolder(declared.name, core.workspace.root))
        core.tool_checks.append(self._tool_checks)

    @property
    def title(self) -> str:
        return self._declared.title

    @property
    def file(self) -> str:
        """The file of the project that made it one of this build system's."""
        return next((name for name in self._declared.files if (self._root / name).is_file()), self._declared.files[0])

    def _commands(self):
        made = {name: entry for name, entry in super()._commands().items() if name in _READING or self._gives(name)}
        if self._declared.commands.check:
            made["check"] = (self.check, True)
        if self._declared.commands.clean:
            made["wipe_rebuild"] = (self.wipe_rebuild, True)
        return made

    def _gives(self, command: str) -> bool:
        """Whether the file gives it: `build` always is, even with no word of its own, as `just` runs its first recipe."""
        return bool(getattr(self._declared.commands, command)) or command == "build"

    # What the program has to say about the project

    def _matters(self, path: str) -> bool:
        return path in self._declared.files

    def _ask(self) -> None:
        """What there is to build: those the file names, and those its command prints when the file has one."""
        self._targets = [self._target(name) for name in target_names(self._declared, self._asked_lines())]

    def _asked_lines(self) -> list[str]:
        if not self._declared.targets.command:
            return []
        code, lines = self._answered(self._words(self._declared.targets.command), self._environment())
        return lines if code == 0 else []

    def _target(self, name: str) -> Target:
        runs = self._declared.targets.runs
        command = tuple(self._words(runs, target=name)) if runs else ()
        return Target(name, GOAL, name, (), folder=str(self._root), command=command, declared=str(self._root / self.file))

    def _read_tests(self) -> list[Test]:
        return []  # where they are written is not known: only a run of them tells

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        return BuildModel(folder, targets=tuple(self._targets), tests=tuple(self._all_tests()), results=self._results.get(self._build.name, ()))

    # What the user runs

    def build(self) -> RunResult:
        """Build what the project makes, with the words the file gives."""
        return self._ran(self._words(self._declared.commands.build), whole=True)[0]

    def build_target(self, target: str) -> RunResult:
        """Build one target of the project. An agent builds only a program or a library, which a target is not known to be."""
        self._check_asked([target])
        return self._ran(self._words(self._declared.commands.build_target, target=target))[0]

    def check(self) -> RunResult:
        """Read the project with the file's own command; what it says shows beside the build's problems."""
        return self._ran(self._words(self._declared.commands.check), source=CHECK_SOURCE)[0]

    def wipe_rebuild(self) -> RunResult:
        """Delete what was built with the file's clean command, then build all of it."""
        wiped = self._plain_run(self._words(self._declared.commands.clean), {})[0]  # its lines say nothing of the sources
        return wiped if wiped.exit_code != 0 or wiped.cancelled else self.build()

    def test(self, names: list[str] | None = None) -> RunResult:
        """Run the tests the file's command runs; what it printed and what it wrote become facts."""
        return self._test(names or [])

    def test_one(self, name: str) -> RunResult:
        return self._test([name])

    def _test(self, names: list[str]) -> RunResult:
        """One run for each name it is asked for, all of them when it is asked for none."""
        if names and not self._declared.commands.test_one:
            raise ToolError(f"{self._declared.title} cannot run one test: its file gives no test_one command")
        since = time.time()
        runs = [self._ran(self._test_words(name)) for name in names or [""]]
        stopped = next((result for result, _lines in runs if result.cancelled), None)
        if stopped is not None:
            return stopped
        lines = [line for _result, printed in runs for line in printed]
        results = results_in(self._declared, lines, self._junit_texts(since))
        return self._keep_results(results, [result for result, _lines in runs], not names)

    def _test_words(self, name: str) -> list[str]:
        """All of them when `name` is empty, else that one: the words the file gives for it."""
        if not name:
            return self._words(self._declared.commands.test)
        return self._words(self._declared.commands.test_one, test=name)

    def _junit_texts(self, since: float) -> list[str]:
        """Those the run wrote: a file older than it says nothing of it."""
        paths = (path for pattern in self._declared.tests.junit for path in self._root.glob(pattern))
        return [text for path in paths if written_at(path) >= since and (text := self._core.runner.read_text(path)) is not None]

    # Running the program

    def _ran(self, words: list[str], *, whole: bool = False, source: str = BUILD_SOURCE) -> tuple[RunResult, tuple[str, ...]]:
        """One run of it, and the lines it printed."""
        messages = _Output(self._declared, self._root)
        result, ended = self._run(lambda _folder: words, messages, whole=whole, source=source)
        return result, ended.lines if ended is not None else ()

    def _words(self, words: list[str], **more: str) -> list[str]:
        """The program, then the words with what the file asks for filled in."""
        return [self._program(), *filled(words, jobs=str(self._workers), **more)]

    @property
    def _workers(self) -> int:
        return self._most_at_once or machine.processors()

    def _environment(self) -> dict[str, str]:
        """What every build has, and what the file gives this one, its words filled in."""
        given = {name: filled([said], jobs=str(self._workers))[0] for name, said in self._declared.environment.items()}
        return {**super()._environment(), **given}

    def _program(self) -> str:
        """The project's own wrapper when the file names one that is there, else the program."""
        found = self._found()
        if found is None:
            raise ToolError(f"{self._declared.title}{NOT_INSTALLED}")
        return found

    def _found(self) -> str | None:
        """What runs: the wrapper of the project, or the program itself, looked for on the PATH."""
        return self._wrapper() or programs.find(self._declared.program, outside=[self._root])

    def _wrapper(self) -> str | None:
        """The file the file names, when it is at the top of the project: it runs in place of the program."""
        return _at_top(self._root, self._declared.wrapper) if self._declared.wrapper else None

    # What is to install

    def _tool_checks(self) -> list[Check]:
        said, found = self._declared.install, self._found() or ""
        why = self._declared.about or f"Builds {self._declared.title} projects"
        return [Check(self._declared.title, why, found, needed=True, fix=_fix(said))]


def _fix(said: str) -> Fix | None:
    """The command the user types to get the program, or the page they go to."""
    return Page(said) if said.startswith("https://") else Typed(said) if said else None


def _once(found: list[Fact]) -> list[Fact]:
    """One problem when both a compiler's line and the file's own pattern read it."""
    return list({(fact.location, fact.message): fact for fact in found}.values())


def _at_top(root: pathlib.Path, name: str, platform: str = sys.platform) -> str | None:
    """`name` in the project's own folder, by its whole path; on Windows also the `.bat` or the `.cmd` it may be."""
    suffixes = _AS_ITS_NAME if platform == "win32" else ("",)
    return next((str(path) for suffix in suffixes if (path := root / f"{name}{suffix}").is_file()), None)


def _wanted(core) -> str | None:
    """The build system that the project's file describes, unless another one already builds the project."""
    builds, wrong = declared_builds()
    core.plugin_failures.extend(each for each in wrong if each not in core.plugin_failures)
    for each, build in builds.items():
        add(each, kind_of(build))  # all of them: a window makes the panels of those a project may have later
    name = project_of(builds, core.workspace.root)
    return name if name and not built_before(core, name) else None


def _start(core, name: str):
    return DeclaredBuildPlugin(core, declared_builds()[0][name]).stop


activate = ByFiles(_wanted, _start, ())
