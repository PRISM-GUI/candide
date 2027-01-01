"""A project that one tool knows all of, as cargo, go and npm do: the tool is asked what there is, its tests are read from
the sources, and it builds, checks and runs them. It runs what the project brings, so nothing of it in a folder the user
does not trust."""

from __future__ import annotations

import dataclasses
import logging
import pathlib
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from candide.core.facts import Fact
from candide.core.trust import Trust
from candide.plugins.build_model import FAILED, Test, TestResult
from candide.plugins.build_plugin import CHECK_SOURCE, BuildPlugin, result_of
from candide.plugins.chip_messages import chip_note
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.coverage_model import Counted, Lines, counted, coverage_facts, for_history, texts_unchanged_since
from candide.plugins.gcov_coverage import SOURCE as COVERAGE_SOURCE
from candide.plugins.meson_jobs import Finished, RunResult

_LOGGER = logging.getLogger(__name__)
LOOK_SECONDS = 30.0
_SETTLE_SECONDS = 0.5  # several files are saved together


class ToolError(ValueError):
    """What was asked cannot be done; the message says why."""


class Messages(Protocol):
    """One run of the tool, fed line by line."""

    compiled: bool  # something was not there already

    def read(self, line: str) -> list[str]:
        """What to show of it."""

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        """`text`: the lines shown, without their colours."""


class ToolchainPlugin(BuildPlugin):
    env: dict[str, str] = {}  # of every command

    def __init__(self, core, system):
        self._root = core.workspace.root
        self._written: list[Test] = []  # the tests of the sources
        self._met: dict[str, Test] = {}  # those only a run tells of: the cases of one, those a macro makes
        self._results: dict[str, tuple[TestResult, ...]] = {}  # of a build folder's last run
        self._worker = ThreadPoolExecutor(1, thread_name_prefix=f"candide-{system.name}")
        self._later: threading.Timer | None = None
        self._closed = False
        super().__init__(core, system)
        self._unwatch = core.workspace.observe(self._files_changed)
        self._look_soon(0)

    def stop(self) -> None:
        self._closed = True
        self._unwatch()
        if self._later is not None:
            self._later.cancel()
        super().stop()
        self._worker.shutdown(cancel_futures=True)

    def _commands(self):
        return {
            "folders": (self.folders, False),
            "model": (self.model, False),
            "tests": (self.tests, False),
            "build": (self.build, True),
            "build_target": (self.build_target, True),
            "test": (self.test, True),
            "test_one": (self.test_one, True),
            "cancel": (self.cancel, False),
        }

    # What a tool fills in

    def _matters(self, path: str) -> bool:
        """Whether a change of this file changes the targets or the tests."""
        raise NotImplementedError

    def _ask(self) -> None:
        """Asks the tool what the project has. On the worker."""

    def _read_tests(self) -> list[Test]:
        """Those of the sources. On the worker."""
        raise NotImplementedError

    def _ended(self, folder: pathlib.Path, messages: Messages) -> None:
        """What a run told besides its problems."""

    # Looking at the project

    def _files_changed(self, paths: set[str]) -> None:
        if any(map(self._matters, paths)):
            self._look_soon(_SETTLE_SECONDS)

    def _look_soon(self, seconds: float) -> None:
        if self._later is not None:
            self._later.cancel()
        self._later = threading.Timer(seconds, self._look_now)
        self._later.daemon = True
        self._later.start()

    def _look_now(self) -> None:
        if not self._closed and Trust().trusts(self._root):
            try:
                self._worker.submit(self._look)
            except RuntimeError:  # it was closed just now
                pass

    def _look(self) -> None:
        """The window is told."""
        try:
            self._ask()
            self._written = self._read_tests()
        except Exception as error:  # no tool, or one that did not answer: what was known stays
            _LOGGER.warning("cannot ask %s about the project", self.title, exc_info=True)
            self._say(f"cannot be asked about the project: {error}")
        self._core.post(self._tell)

    def _tell(self) -> None:
        workspace = self._core.workspace
        folder = next((each for each in self._build.folders() if workspace.active_build and each.name == workspace.active_build.name), None)
        if folder is not None and folder != workspace.active_build:
            workspace.set_active_build(folder)  # what is built goes elsewhere than was thought
        else:
            workspace.tell_model()

    def _answered(self, argv: list[str], env: dict[str, str], folder: pathlib.Path | None = None) -> tuple[int, list[str]]:
        """What the tool answers, shown nowhere."""
        lines: list[str] = []
        code = self._core.runner.run(argv, folder or self._root, lines.append, env=env).wait(LOOK_SECONDS)
        return code, lines

    def _say(self, problem: str) -> None:
        self._core.post(lambda: self._core.set_status(f"{self.title}: {problem}"))

    # The tests: written once in the sources, and run in several cases for some

    def _all_tests(self) -> list[Test]:
        """One written once and run in several cases shows as its cases, once they are known; itself too when it is what failed."""
        written = {test.name for test in self._written}
        cases = {name.rpartition("::")[0] for name in self._met}
        failed = {result.name for results in self._results.values() for result in results if result.result in FAILED}
        shown = [test for test in self._written if test.name not in cases or test.name in failed]
        return [*shown, *(test for name, test in self._met.items() if name not in written)]

    def _known(self, names: list[str]) -> list[str]:
        """Each test of a module, a file or a folder that is named."""
        tests = [test.name for test in self._all_tests()]
        return list(dict.fromkeys(test for name in names for test in ([each for each in tests if is_in(each, name)] or [name])))

    def _note_met(self, results: Iterable[TestResult], complete: bool) -> None:
        written = {test.name: test for test in self._written}
        met = {} if complete else dict(self._met)
        for result in results:
            if result.name not in written:
                of = written.get(result.name.rpartition("::")[0])  # the test it is a case of
                path, line = result.written_at or ((of.path, of.line) if of else ("", 0))
                met[result.name] = Test(result.name, (), path, line)
        self._met = met

    def _count(self, lines: Lines, started: float) -> Counted:
        """The lines that a run begun at `started` told of, now what the editors show."""
        facts = coverage_facts(lines, self._root, texts_unchanged_since(self._root, started), COVERAGE_SOURCE)
        self._show_lines(facts)
        return counted(facts)

    def _keep_results(self, results: tuple[TestResult, ...], said: list[RunResult], complete: bool, lines: Counted = Counted(), watched: bool = False) -> RunResult:
        """`said`: how each run ended. `complete`: every test was asked for."""
        folder = self._core.workspace.active_build
        errors, warnings = (sum(getattr(result, name) for result in said) for name in ("errors", "warnings"))
        seconds, code = sum(result.seconds for result in said), next((result.exit_code for result in said if result.exit_code), 0)
        ended: dict = {}
        if results and folder is not None:
            self._note_met(results, complete and not errors)
            self._results[folder.name] = results
            ended = self._keep_tests(self._read_model(folder.path), Finished(code, False, seconds, ()), complete and not errors, [*map(for_history, lines.facts)], watched)
        self._core.post(self._tell)
        return RunResult(commands_of(said), code, False, seconds, errors, warnings, coverage=lines.said, **ended)

    # Running the tool

    def _on_active(self, argv_of, cancellable: bool, then=None, **how) -> RunResult:
        self._check_trusted()
        return super()._on_active(argv_of, cancellable, then, **how)

    def _check_trusted(self) -> None:
        check_trusted(self.title, self._root)

    def _run(
        self, argv_of: Callable[[pathlib.Path], list[str]], messages: Messages, *, whole: bool = False, source: str = BUILD_SOURCE,
        env: dict[str, str] | None = None, cwd: pathlib.Path | None = None,
    ) -> tuple[RunResult, Finished | None]:
        """One run of the tool; its errors and warnings become facts of `source`. `whole`: it is a build of everything."""
        ended = []

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            ended.append(finished)
            found = [dataclasses.replace(fact, source=source) for fact in messages.problems(finished.exit_code != 0, list(finished.lines))]
            self._ended(folder, messages)
            self._replace_facts(source, found)
            if source == BUILD_SOURCE:
                self._record(finished, messages, found, whole)
            severities = [fact.data["severity"] for fact in found]
            return result_of(finished, errors=severities.count("error"), warnings=severities.count("warning"), note=chip_note(finished.lines))

        result = self._on_active(argv_of, True, facts, read=messages.read, env={**self.env, **(env or {})}, cwd=cwd)
        return result, ended[0] if ended else None

    def _plain_run(self, argv: list[str], env: dict[str, str], cwd: pathlib.Path | None = None) -> tuple[RunResult, Finished | None]:
        """One run whose lines say nothing of the sources."""
        ended: list[Finished] = []
        result = self._on_active(lambda _folder: argv, True, lambda _folder, finished: ended.append(finished) or result_of(finished), env={**self.env, **env}, cwd=cwd)
        return result, ended[0] if ended else None

    def _record(self, finished: Finished, messages: Messages, found: list[Fact], whole: bool) -> None:
        if messages.compiled or found:
            ok = finished.exit_code == 0  # the tool tells again of what it did not compile again: a whole build says it all
            self._core.facts.record(BUILD_SOURCE, found, commit=self._core.commit(), complete=whole and ok, ok=ok, seconds=finished.seconds)


def commands_of(ran: list[RunResult]) -> str:
    """One behind the other; each that goes to a folder comes back."""
    said = [result.command for result in ran]
    return " && ".join(f"({each})" if len(said) > 1 and each.startswith("cd ") else each for each in said)


def check_trusted(title: str, root: pathlib.Path) -> None:
    """A tool that runs what a project brings runs nothing in a folder the user does not trust."""
    if not Trust().trusts(root):
        raise ToolError(f"{title} runs programs the project brings: trust this folder first")


def is_in(name: str, group: str) -> bool:
    """Whether the test `name` is `group`, or is in that module, file or folder."""
    return name == group or name.startswith((f"{group}::", f"{group}/"))
