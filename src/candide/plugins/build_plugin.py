"""What Candide does with a project's build folders whatever makes them: pick the active one, build and
test it through the core's runner, and keep what came out as facts. Meson and CMake each fill it in."""

import dataclasses
import functools
import json
import logging
import os
import pathlib
import time
from collections.abc import Callable, Iterable, Sequence

from candide.core import build_limit, python_choice
from candide.core.ansi import OWN_COLOURS
from candide.core.commands import CALLER
from candide.core.build_system import with_folders
from candide.core.facts import Fact
from candide.core.files import read_json, write_atomic
from candide.core.location import Location, Position, Range
from candide.core.memory_checks import is_watched_folder
from candide.core.memory_reports import LEAKS_REFUSED
from candide.core.told_once import told_once
from candide.core.packages_named import modules_not_found
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, BuildSystem, environment_python, is_vendored
from candide.plugins import coverage_model, gcov_coverage
from candide.plugins.build_model import FAILED, PASSED, PROGRAMS_AND_LIBRARIES, BuildModel, TestResult, compiled_files
from candide.plugins.chip_messages import build_diagnostics, chip_note
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import shown
from candide.plugins.failing_place import every_failure, what_failed, where_failed
from candide.plugins.meson_jobs import Finished, Jobs, RunResult
from candide.plugins.ninja_log import Step, longest, made, read_steps

_LOGGER = logging.getLogger(__name__)
CHECK_SOURCE = "build.check"  # what a linter says: a build does not take it back
FAILURES_SOURCE = "build.failures"  # the lines where tests failed, as problems
TEST_SOURCE = "meson.test"  # of CMake's too, as BUILD_SOURCE: what Trends reads
_MAX_SAVED_BYTES = 100_000
_TOP = Range(Position(0, 0), Position(0, 0))


class BuildPlugin:
    """Registers `<name>.build`, `<name>.test`...; a subclass has the program's command lines."""

    title = ""  # "Meson"
    file = ""  # the project file at the root
    failures_are_problems = True  # not for one that makes problems of what its tests print

    def __init__(self, core, system: BuildSystem):
        self._core = core
        self._build = system
        self._jobs = Jobs(core.runner, core.output, environment=self._environment)
        core.workspace.build_systems.append(system)
        saved = self._saved()
        self._restore(saved)
        self._activate(saved.get("active"))
        self._register(self._commands())
        core.build_environments[self._build.name] = self._environment

    def _commands(self) -> dict[str, tuple[Callable, bool]]:
        """Each with whether it changes something."""
        return {
            "folders": (self.folders, False),
            "model": (self.model, False),
            "tests": (self.tests, False),
            "outdated": (self.outdated, False),
            "select": (self.select, True),
            "setup": (self.setup, True),
            "build": (self.build, True),
            "build_target": (self.build_target, True),
            "test": (self.test, True),
            "test_one": (self.test_one, True),
            "reconfigure": (self.reconfigure, True),
            "wipe_rebuild": (self.wipe_rebuild, True),
            "configure": (self.configure, True),
            "cancel": (self.cancel, False),
        }

    def _register(self, commands: dict[str, tuple[Callable, bool]]) -> None:
        for name, (function, mutating) in commands.items():
            self._core.commands.command(f"{self._build.name}.{name}", mutating=mutating)(function)

    def stop(self) -> None:
        self._jobs.cancel_all()
        self._give_back()

    def _give_back(self) -> None:
        """What the project lends to no plugin that left it."""
        core = self._core
        core.build_environments.pop(self._build.name, None)
        core.tool_checks[:] = [each for each in core.tool_checks if getattr(each, "__self__", None) is not self]
        if core.board.now is not None and core.board.now.build == f"{self._build.name}.build":
            core.board.show(None)
        if self._build in core.workspace.build_systems:
            core.workspace.build_systems.remove(self._build)

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        raise NotImplementedError

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        raise NotImplementedError

    def _test(self, names: list[str]) -> RunResult:
        raise NotImplementedError

    def _counts_lines(self, model: BuildModel) -> bool:
        """Whether the folder was built for its tests to count the lines they run."""
        return False

    def _compiler(self, folder: pathlib.Path) -> tuple[str, str]:
        """Its id and program."""
        return "", ""

    def _changed_files(self, folder: pathlib.Path) -> list[str]:
        """Those the folder was made from that are newer than it."""
        return []

    def outdated(self) -> list[str]:
        """The build files (meson.build, CMakeLists.txt...) changed since the active folder was made. A build, or
        reconfigure, takes them in; until then errors shown in C and C++ files may be old ones."""
        folder = self._core.workspace.active_build
        return [] if folder is None else self._changed_files(folder.path)

    def tests(self) -> list[str]:
        """List the tests of the active build folder."""
        model = self.model()
        return [] if model is None else [test.name for test in model.tests]

    def folders(self) -> list[str]:
        """The project's build folders, the active one first."""
        return [folder.name for folder in self._build.folders()]

    def model(self) -> BuildModel | None:
        """The active build folder: targets, tests, options, last results."""
        folder = self._core.workspace.active_build
        return None if folder is None else self._read_model(folder.path)

    def select(self, name: str) -> str:
        """Make build folder `name` the active one; it stays active after a restart."""
        # What _activate chose, not workspace.active_build: the change lands later, on the UI thread.
        if self._activate(name) != name:
            raise ValueError(f"no {self.title} build folder named {name!r}")
        self._save(active=name)
        return name

    def build(self) -> RunResult:
        """Build the active folder; its errors and warnings become facts. A microcontroller's project that has none yet
        gets one."""
        made = self._first_folder()
        return self._compile([]) if made is None or made.exit_code == 0 else made

    def build_target(self, target: str) -> RunResult:
        """Build one target of the active folder. An agent's is a program or a library: another could do anything, as load a board."""
        return self._compile([target])

    def test_one(self, name: str) -> RunResult:
        """Run one test of the active folder."""
        return self._test([name])

    def cancel(self) -> None:
        """Stop the running builds and test runs (a setup or configure finishes first)."""
        self._jobs.cancel_all()

    def _compile(self, targets: list[str]) -> RunResult:
        self._check_asked(targets)
        return self._built(lambda folder: self._build_argv(folder, targets), whole=not targets)

    def _check_asked(self, targets: Iterable[str]) -> None:
        """An agent's build never needs more than the yes to building: what else a project's targets do is not known."""
        if CALLER.get() is None:
            return
        model = self.model()  # None: not set up, or not to be read
        made = {target.name for target in model.targets if target.type in PROGRAMS_AND_LIBRARIES} if model is not None else set()
        if others := [target for target in targets if target not in made]:
            raise ValueError(
                f"{', '.join(others)}: not a program or a library of this build, and an agent builds only those. "
                "A microcontroller's board is loaded with mcu.load, which asks the user"
            )

    def _built(self, argv_of, whole: bool) -> RunResult:
        before = self._ninja_steps()

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            found = build_diagnostics(finished.lines, folder, self._core.workspace.root)
            self._replace_facts(BUILD_SOURCE, found)
            took = self._record_build(folder, finished, found, before, whole)
            errors, warnings = ([fact for fact in told_once(found) if fact.data["severity"] == severity] for severity in ("error", "warning"))
            own = sum(not is_vendored(fact.location.path) for fact in warnings)
            others = f"{len(warnings) - own}{'' if own else ' warnings'} in its libraries" if len(warnings) > own else ""
            return result_of(finished, errors=len(errors), warnings=own, note=", ".join(filter(None, [others, took, self._note(folder, finished), chip_note(finished.lines)])))

        return self._on_active(argv_of, True, facts)

    def _environment(self) -> dict[str, str]:
        """The project's Python environment as in the Terminal panel: what Meson and CMake find is the Python with the project's packages."""
        root = self._core.workspace.root
        python = environment_python(root) if Trust().trusts(root) else None
        activated = {} if python is None else python_choice.activated(python, os.environ)
        return {**build_limit.environment(self._most_at_once), **activated, **({} if self._core.firmware is None else self._core.firmware.environment())}

    @property
    def _most_at_once(self) -> int:
        """Files compiled at the same time; 0: as the program that builds chooses."""
        return build_limit.files_at_once(self._core.settings.current.build_jobs)

    def _first_folder(self) -> RunResult | None:
        """What setting it up gave; None when there is nothing to set up."""
        if self._core.workspace.active_build is not None or self._core.firmware is None:
            return None
        asked = self._core.firmware.first_setup()
        if asked is None:
            return None
        made = self.setup(**asked)
        self._core.wait_until_posted()  # it is made active there
        return made

    def _note(self, folder: pathlib.Path, finished: Finished) -> str:
        return self._core.firmware.note(folder) if self._core.firmware is not None and finished.exit_code == 0 else ""

    def _on_active(self, argv_of, cancellable: bool, then=None, cwd: pathlib.Path | None = None, **how) -> RunResult:
        """`cwd`: else the project's folder. `how`: more for the job that runs it."""
        folder = self._core.workspace.active_build
        if folder is None:
            return RunResult("", -1, False, 0.0)
        argv = argv_of(folder.path)
        root = self._core.workspace.root
        said = self._said(argv) if cwd in (None, root) else f"cd {shown(cwd, root)} && {self._said(argv)}"
        run = functools.partial(self._jobs.run, folder.name, argv, cwd or root, cancellable=cancellable, title=said, **how)
        finished = run()
        if not finished.cancelled and finished.exit_code and self._mended(folder, finished.lines):
            finished = run()
        self._configured_again(folder.path, finished)
        if finished.cancelled or then is None:
            return result_of(finished, command=said)
        return dataclasses.replace(then(folder.path, finished), command=said)

    def _configured_again(self, folder: pathlib.Path, finished: Finished) -> None:
        """A command that ran in a build folder may have configured it first."""

    def _mended(self, folder: BuildFolder, lines: Sequence[str]) -> bool:
        """Whether what made a command print `lines` and fail is mended, so that it can run again."""
        return False

    def _said(self, argv: list[str]) -> str:
        """The command as it is shown."""
        return " ".join(argv)

    def _replace_facts(self, source: str, found: list[Fact]) -> None:
        by_path: dict[str, list[Fact]] = {}
        for fact in found:
            by_path.setdefault(fact.location.path, []).append(fact)
        self._core.facts.replace_source(source, by_path)

    def _ninja_steps(self) -> dict[str, Step]:
        folder = self._core.workspace.active_build
        return {} if folder is None else read_steps(self._core.runner.read_text(folder.path / ".ninja_log"))

    def _record_build(
        self, folder: pathlib.Path, finished: Finished, found: list[Fact], before: dict[str, Step], whole: bool
    ) -> str:
        """Keeps what it found and how long each file took; which ones took the most, in words."""
        # simplify: ninja only; with another backend no step is seen and only failed builds are kept.
        steps = read_steps(self._core.runner.read_text(folder / ".ninja_log"))
        ran = made(before, steps)
        if not ran and not found:
            return ""  # nothing to do: not worth a run
        objects = compiled_files(folder, self._core.workspace.root, self._core.runner.read_text)
        ok = finished.exit_code == 0
        # Only a build that compiled every file prints every file's warnings.
        complete = whole and ok and all(output in ran for output in objects if output in steps)
        times = [
            Fact("compile" if output in objects else "build_step", Location(objects.get(output, output), _TOP), BUILD_SOURCE, None,
                 value=step.seconds, data={"start": step.start / 1000})
            for output, step in ran.items()
        ]
        self._core.facts.record(
            BUILD_SOURCE, [*found, *times], commit=self._core.commit(), complete=complete,
            ok=ok, seconds=finished.seconds,
        )
        return longest(ran, objects, finished.seconds)

    def _run_tests(self, names: list[str], argv_of, repeats: bool = False) -> RunResult:
        """Runs the active folder's tests; their results, and the lines they ran, become facts."""
        started, model, checks = time.time(), self.model(), self._core.memory_checks
        counts_lines = model is not None and self._counts_lines(model)
        if counts_lines:
            gcov_coverage.forget_counts(model.folder)

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            made = self._read_model(folder)
            if not checks.leaks_refused and any(LEAKS_REFUSED in result.output for result in made.results):
                checks.leaks_refused = True
                return self._run_tests(names, argv_of, repeats)
            counted = coverage_model.counted(*self._lines_run(folder, started)) if counts_lines else coverage_model.Counted()
            ended = self._keep_tests(made, finished, not names, [*map(coverage_model.for_history, counted.facts)])
            lacking = modules_not_found(result.output for result in made.results if result.result in FAILED)
            ended |= {} if names or made.results or finished.exit_code else {"note": NO_TESTS}
            return result_of(finished, **ended, coverage=counted.said, not_found=lacking, runs=self._times_run(made, finished) if repeats else 0)

        return self._on_active(argv_of, True, facts, env=OWN_COLOURS | checks.environment(stops=True))

    def _times_run(self, model: BuildModel, _finished: Finished) -> int:
        """How many times the test that repeated most did."""
        return max((result.runs for result in model.results), default=0)

    def _lines_run(self, folder: pathlib.Path, started: float) -> tuple[list[Fact], str]:
        gcov = gcov_coverage.gcov_of(*self._compiler(folder))
        lines, problem = gcov_coverage.read_lines(self._core, self._jobs, folder, gcov, started)
        self._show_lines(lines)
        return lines, problem

    def _show_lines(self, lines: list[Fact]) -> None:
        if lines:
            self._core.facts.replace_source(gcov_coverage.SOURCE, {fact.location.path: [fact] for fact in lines})

    def _keep_tests(self, model: BuildModel, finished: Finished, complete: bool, more: list[Fact] | None = None, watched: bool = False) -> dict[str, object]:
        """The results as facts, now and in the history (with `more`); what a RunResult says of them. `watched`: with checks that make
        them many times slower, which no time in Trends compares with."""
        kept = self._replace_test_facts(model)
        if kept and not watched and not is_watched_folder(model.folder.name):
            self._core.facts.record(
                TEST_SOURCE, [*kept, *(more or [])], commit=self._core.commit(), complete=complete,
                ok=finished.exit_code == 0, seconds=finished.seconds,
            )
        failed = tuple(result.name for result in model.results if result.result in FAILED)
        return {"failed_tests": failed, "passed_tests": sum(result.result in PASSED for result in model.results)}

    def _replace_test_facts(self, model: BuildModel) -> list[Fact]:
        """Each where it failed, else where it is declared, else at the top of the project's build file."""
        root, declared = self._core.workspace.root, {test.name: (test.path, test.line) for test in model.tests if test.path}
        by_path: dict[str, list[Fact]] = {}
        failures = self._failures_of_others(model)
        for result in model.results:
            failed_at = where_failed(result, model.paths_from, root) if result.result in FAILED else None
            path, line = failed_at or declared.get(result.name) or (self.file, 0)
            at = Range(Position(line, 0), Position(line, 0))
            fact = Fact("test", Location(path, at), TEST_SOURCE, None, result.result, result.duration,
                        data={"name": result.name, "duration": result.duration})
            by_path.setdefault(path, []).append(fact)
            if result.result in FAILED and self.failures_are_problems:
                failures += _failures_of(result, declared, model, root)
        self._core.facts.replace_source(TEST_SOURCE, by_path)
        self._replace_facts(FAILURES_SOURCE, failures)
        return [fact for facts in by_path.values() for fact in facts]

    def _failures_of_others(self, model: BuildModel) -> list[Fact]:
        """What the tests that did not run this time had to say, while they are there."""
        left_out = {test.name for test in model.tests} - {result.name for result in model.results}
        known = self._core.facts.all("diagnostic")
        return [fact for fact in known if fact.source == FAILURES_SOURCE and (fact.data or {}).get("test") in left_out]

    def _activate(self, preferred: str | None) -> str | None:
        """Make `preferred` (else the first folder) active; returns the chosen folder's name."""
        folders = self._build.folders()
        chosen = next((folder for folder in folders if folder.name == preferred), None)
        chosen = chosen or (folders[0] if folders else None)
        if chosen is None:
            return None
        self._core.post(lambda: self._make_active(chosen))
        return chosen.name

    def _make_active(self, folder: BuildFolder) -> None:
        """Not for a part that another system builds, as the `package.json` of a CMake project: CMake would run in it. Posted, when all plugins are there."""
        if with_folders(self._core) in (self._build.name, None):
            self._core.workspace.set_active_build(folder)

    def _restore(self, saved: dict) -> None:
        """What a build system keeps of its own, before a folder is chosen."""

    def _saved(self) -> dict:
        if self._core.persist_dir is None:
            return {}
        saved = read_json(self._core.persist_dir / f"{self._build.name}.kept", _MAX_SAVED_BYTES, allow_symlink=False)
        return saved if isinstance(saved, dict) else {}

    def _save(self, **changes) -> None:
        if self._core.persist_dir is None:
            return
        try:
            file = self._core.persist_dir / f"{self._build.name}.kept"
            write_atomic(file, json.dumps({**self._saved(), **changes}))
        except OSError:
            _LOGGER.exception("cannot save the choices about the build folders")


NO_TESTS = "this build has no tests"


def result_of(finished: Finished, command: str = "", **counts) -> RunResult:
    lacked = finished.exit_code != 0 and build_limit.ran_out(finished.lines)
    modules = modules_not_found(finished.lines) if finished.exit_code else ()  # of a script of the build, or those it asks Python for
    return RunResult(command, finished.exit_code, finished.cancelled, finished.seconds, out_of_memory=lacked, **{"not_found": modules, **counts})


def _failure(test: str, place: tuple[str, int], said: str, notes: list[str]) -> Fact:
    at = Position(place[1], 0)
    return Fact("diagnostic", Location(place[0], Range(at, at)), FAILURES_SOURCE, None, f"{test}: {said}", data={"severity": "error", "test": test, "notes": notes})


def _failures_of(result: TestResult, declared: dict[str, tuple[str, int]], model: BuildModel, root: pathlib.Path) -> list[Fact]:
    """What a failed test said, at each line of the project it names: at the line it is declared on when it names none, as a test
    killed by an assertion of the library it called does. Nowhere when even that is not known: what it said stays in its message."""
    found = every_failure(result, model.paths_from, root)
    if found:
        return [_failure(result.name, *failure) for failure in found]
    own = declared.get(result.name)
    if own is None:
        return []
    return [_failure(result.name, own, what_failed(result.output) or result.message or result.result.lower(), [])]
