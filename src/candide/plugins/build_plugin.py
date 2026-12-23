"""What Candide does with a project's build folders whatever makes them: pick the active one, build and
test it through the core's runner, and keep what came out as facts. Meson and CMake each fill it in."""

import dataclasses
import json
import logging
import pathlib
from collections.abc import Callable

from candide.core.facts import Fact
from candide.core.files import read_json
from candide.core.location import Location, Position, Range
from candide.core.workspace import BuildSystem
from candide.plugins.build_model import FAILED, BuildModel, compiled_files
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import diagnostics
from candide.plugins.meson_jobs import Finished, Jobs, RunResult
from candide.plugins.ninja_log import Step, made, read_steps

_LOGGER = logging.getLogger(__name__)
TEST_SOURCE = "meson.test"  # of CMake's too, as BUILD_SOURCE: what Trends reads
_MAX_SAVED_BYTES = 100_000
_TOP = Range(Position(0, 0), Position(0, 0))


class BuildPlugin:
    """Registers `<name>.build`, `<name>.test`...; a subclass has the program's command lines."""

    title = ""  # "Meson"
    file = ""  # the project file at the root

    def __init__(self, core, system: BuildSystem):
        self._core = core
        self._build = system
        self._jobs = Jobs(core.runner, core.output)
        core.workspace.build_systems.append(system)
        self._activate(self._saved_choice())
        self._register({
            "folders": (self.folders, False),
            "model": (self.model, False),
            "tests": (self.tests, False),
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
        })

    def _register(self, commands: dict[str, tuple[Callable, bool]]) -> None:
        for name, (function, mutating) in commands.items():
            self._core.commands.command(f"{self._build.name}.{name}", mutating=mutating)(function)

    def stop(self) -> None:
        self._jobs.cancel_all()

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        raise NotImplementedError

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        raise NotImplementedError

    def _test(self, names: list[str]) -> RunResult:
        raise NotImplementedError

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
        self._save_choice(name)
        return name

    def build(self) -> RunResult:
        """Build the active folder; its errors and warnings become facts."""
        return self._compile([])

    def build_target(self, target: str) -> RunResult:
        """Build one target of the active folder."""
        return self._compile([target])

    def test_one(self, name: str) -> RunResult:
        """Run one test of the active folder."""
        return self._test([name])

    def cancel(self) -> None:
        """Stop the running builds and test runs (a setup or configure finishes first)."""
        self._jobs.cancel_all()

    def _compile(self, targets: list[str]) -> RunResult:
        before = self._ninja_steps()

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            found = diagnostics(finished.lines, folder, self._core.workspace.root)
            self._replace_build_facts(found)
            self._record_build(folder, finished, found, before, whole=not targets)
            severities = [fact.data["severity"] for fact in found]
            return result_of(finished, errors=severities.count("error"), warnings=severities.count("warning"))

        return self._on_active(lambda folder: self._build_argv(folder, targets), True, facts)

    def _on_active(self, argv_of, cancellable: bool, then=None) -> RunResult:
        folder = self._core.workspace.active_build
        if folder is None:
            self._core.set_status(f"No {self.title} build folder: set one up first")
            return RunResult("", -1, False, 0.0)
        argv = argv_of(folder.path)
        finished = self._jobs.run(folder.name, argv, self._core.workspace.root, cancellable=cancellable)
        if finished.cancelled or then is None:
            return result_of(finished, command=" ".join(argv))
        return dataclasses.replace(then(folder.path, finished), command=" ".join(argv))

    def _replace_build_facts(self, found: list[Fact]) -> None:
        by_path: dict[str, list[Fact]] = {}
        for fact in found:
            by_path.setdefault(fact.location.path, []).append(fact)
        self._core.facts.replace_source(BUILD_SOURCE, by_path)

    def _ninja_steps(self) -> dict[str, Step]:
        folder = self._core.workspace.active_build
        return {} if folder is None else read_steps(self._core.runner.read_text(folder.path / ".ninja_log"))

    def _record_build(
        self, folder: pathlib.Path, finished: Finished, found: list[Fact], before: dict[str, Step], whole: bool
    ) -> None:
        # simplify: ninja only; with another backend no step is seen and only failed builds are kept.
        steps = read_steps(self._core.runner.read_text(folder / ".ninja_log"))
        ran = made(before, steps)
        if not ran and not found:
            return  # nothing to do: not worth a run
        objects = compiled_files(folder, self._core.workspace.root, self._core.runner.read_text)
        ok = finished.exit_code == 0
        # Only a build that compiled every file prints every file's warnings.
        complete = whole and ok and all(output in ran for output in objects if output in steps)
        times = [
            Fact("compile", Location(path, _TOP), BUILD_SOURCE, None, value=ran[output].seconds)
            for output, path in objects.items()
            if output in ran
        ]
        self._core.facts.record(
            BUILD_SOURCE, [*found, *times], commit=self._core.commit(), complete=complete,
            ok=ok, seconds=finished.seconds,
        )

    def _keep_tests(self, results, finished: Finished, complete: bool, more: list[Fact] | None = None) -> tuple[str, ...]:
        """The results as facts, now and in the history (with `more`); the names of the failed ones."""
        if kept := self._replace_test_facts(results):
            self._core.facts.record(
                TEST_SOURCE, [*kept, *(more or [])], commit=self._core.commit(), complete=complete,
                ok=finished.exit_code == 0, seconds=finished.seconds,
            )
        return tuple(result.name for result in results if result.result in FAILED)

    def _replace_test_facts(self, results) -> list[Fact]:
        # simplify: all point at the project's top file, though CMake gives a test's line.
        facts = [
            Fact("test", Location(self.file, _TOP), TEST_SOURCE, None, result.result, result.duration,
                 data={"name": result.name, "duration": result.duration})
            for result in results
        ]
        self._core.facts.replace_source(TEST_SOURCE, {self.file: facts})
        return facts

    def _activate(self, preferred: str | None) -> str | None:
        """Make `preferred` (else the first folder) active; returns the chosen folder's name."""
        folders = self._build.folders()
        chosen = next((folder for folder in folders if folder.name == preferred), None)
        chosen = chosen or (folders[0] if folders else None)
        if chosen is None:
            return None
        self._core.post(lambda: self._core.workspace.set_active_build(chosen))
        return chosen.name

    def _saved_choice(self) -> str | None:
        if self._core.persist_dir is None:
            return None
        saved = read_json(self._core.persist_dir / f"{self._build.name}.json", _MAX_SAVED_BYTES, allow_symlink=False)
        try:
            return saved["active"]
        except (KeyError, TypeError):
            return None

    def _save_choice(self, name: str) -> None:
        if self._core.persist_dir is None:
            return
        try:
            (self._core.persist_dir / f"{self._build.name}.json").write_text(json.dumps({"active": name}), encoding="utf-8")
        except OSError:
            _LOGGER.exception("cannot save the active build folder")


def result_of(finished: Finished, command: str = "", **counts) -> RunResult:
    return RunResult(command, finished.exit_code, finished.cancelled, finished.seconds, **counts)
