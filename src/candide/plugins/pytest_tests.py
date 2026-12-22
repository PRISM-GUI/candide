"""Running the project's pytest tests with the project's Python: all, some or the failed ones.
Results arrive while pytest runs (`candide_pytest` writes them to a file read here), and become
facts: the Tests panel, the Problems panel and the Trends tab read them."""

from __future__ import annotations

import os
import pathlib
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.core import Core
from candide.core.workspace import project_python, worktree_owner
from candide.plugins.meson_jobs import Finished, Jobs
from candide.plugins.pytest_model import (
    FAILURES, SOURCE, Test, counts, fact_of, file_of, from_facts, problems, records, reported, without_gone,
)
from candide.plugins.run import python_env

CHANNEL = "tests"
FIND_CHANNEL = "tests.find"  # in no panel: thousands of names
_REPORTER = pathlib.Path(__file__).parent.parent / "pytest_reporter"
_TEST_FILE = re.compile(r"(test_.*|.*_test|conftest)\.py")
_POLL_SECONDS = 0.25
_MAX_IDS_CHARS = 20_000  # Windows refuses a command line over 32 767 characters
_TOLD = 20  # failures described in a command's answer
_FAILED_START = (3, 4)  # pytest's internal error, and options it refuses


@dataclass(frozen=True)
class TestRun:
    __test__ = False

    exit_code: int
    cancelled: bool
    seconds: float
    summary: str
    failures: tuple[str, ...] = ()  # "id: message (file:line)", the first ones
    problem: str = ""  # why pytest could not run

    def __str__(self) -> str:
        """One line for the status bar."""
        if self.problem:
            return self.problem
        ending = "stopped" if self.cancelled else f"in {self.seconds:.1f} s"
        return f"{self.summary or 'no tests'} ({ending})"


class PytestPlugin:
    def __init__(self, core: Core):
        self._core = core
        self._jobs = Jobs(core.runner, core.output, channel=CHANNEL)
        self._lock = threading.Lock()  # around _tests and _observers
        self._tests = from_facts(core.facts.all("test"))
        self._observers: list[Callable[[], None]] = []
        for name, function, mutating in (
            ("tests.list", self.names, False),
            ("tests.find", self.find, True),
            ("tests.run", self.run, True),
            ("tests.run_failed", self.run_failed, True),
            ("tests.stop", self.stop, False),
        ):
            core.commands.command(name, mutating=mutating)(function)
        core.tests = self

    def known(self) -> dict[str, Test]:
        with self._lock:
            return dict(self._tests)

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """`callback()` when the known tests or their results changed, on the thread that ran them."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def names(self, failed_only: bool = False) -> list[str]:
        """List the project's known pytest tests, each with its last result (tests.find looks for
        new ones, tests.run runs them)."""
        return [
            f"{test.id}  {test.result or 'not run'}" for test in self.known().values() if test.bad or not failed_only
        ]

    def find(self) -> TestRun:
        """Ask pytest for the project's tests, without running them (it imports the test files)."""
        return self._pytest(["--collect-only", "-q"], (), FIND_CHANNEL)

    def run(self, ids: list[str] | None = None) -> TestRun:
        """Run pytest tests, given as pytest names them: a folder, a file, `file::Class` or
        `file::test`; all of them without `ids`. The failures are in the answer and in Problems."""
        chosen = tuple(ids or ())
        for id in chosen:
            refuse_option(id)
        return self._pytest([], chosen, CHANNEL)

    def run_failed(self) -> TestRun:
        """Run again the pytest tests that failed last time they ran."""
        failed = [test.id for test in self.known().values() if test.bad]
        if not failed:
            return TestRun(0, False, 0.0, "", problem="No failed test to run again")
        return self.run(_short_enough(failed))

    def stop(self) -> str:
        """Stop the running tests; the results so far are kept."""
        return "stopped" if self._jobs.cancel_all() else "Nothing is running"

    def _pytest(self, options: list[str], chosen: tuple[str, ...], channel: str) -> TestRun:
        root = self._core.workspace.root
        python = str(project_python(root))
        # --rootdir: else a test's name would depend on the tests asked for.
        going_on = ["--continue-on-collection-errors"]  # one broken file must not hide the others
        argv = [python, "-m", "pytest", "-p", "candide_pytest", "--rootdir=.", *going_on, *options, *chosen]
        with tempfile.TemporaryDirectory(prefix="candide-tests-") as folder:
            report = pathlib.Path(folder) / "report.jsonl"
            report.touch()
            with _Following(report, self._merge) as following:
                finished = self._jobs.run(
                    channel, argv, root, cancellable=True, env=_env(self._core, report), channel=channel
                )
            return self._ended(finished, following.records, chosen, python, ran=channel == CHANNEL)

    def _merge(self, news: list[dict]) -> None:
        with self._lock:
            for record in news:
                self._tests.update(reported(self._tests, record, self._core.workspace.root))
        self._changed()

    def _ended(
        self, finished: Finished, told: list[dict], chosen: tuple[str, ...], python: str, ran: bool
    ) -> TestRun:
        problem = _problem(finished, told, python)
        if problem:
            return TestRun(finished.exit_code, finished.cancelled, finished.seconds, "", problem=problem)
        seen = {id for record in told for id in _ids(record)}
        whole = not finished.cancelled and any(r["kind"] == "end" and not r["stopped"] for r in told)
        before = self.known()
        if whole:
            with self._lock:
                self._tests = without_gone(self._tests, seen, chosen)
            self._changed()
        known = self.known()
        changed = seen | (before.keys() - known.keys())
        self._keep({test.path for tests in (before, known) for id, test in tests.items() if id in changed}, known)
        results = [known[r["id"]] for r in told if r["kind"] in ("result", "broken") and r["id"] in known]
        if ran and results:
            self._core.facts.record(
                SOURCE, [fact_of(test) for test in results], commit=self._core.commit(),
                complete=whole and not chosen, ok=finished.exit_code == 0, seconds=finished.seconds,
            )
        shown = results if ran else [test for id, test in known.items() if id in seen]
        failed = [test for test in results if test.bad]
        summary = counts(shown) if ran else f"{len(shown)} test{'s' if len(shown) != 1 else ''} found"
        return TestRun(
            finished.exit_code, finished.cancelled, finished.seconds, summary, tuple(map(_told, failed[:_TOLD]))
        )

    def _keep(self, files: set[str], known: dict[str, Test]) -> None:
        """The facts of the tests written in `files`, and every failure."""
        by_file: dict[str, list] = {file: [] for file in files}
        for test in known.values():
            if test.path in by_file:
                by_file[test.path].append(fact_of(test))
        self._core.facts.replace_files(SOURCE, by_file)
        self._core.facts.replace_source(FAILURES, problems(known.values()))

    def _changed(self) -> None:
        for callback in list(self._observers):
            callback()


class _Following:
    """Reads a growing file of JSON lines on a thread; `tell` gets each batch of new records."""

    def __init__(self, path: pathlib.Path, tell: Callable[[list[dict]], None]):
        self.records: list[dict] = []
        self._path = path
        self._tell = tell
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._follow, daemon=True)

    def __enter__(self) -> _Following:
        self._thread.start()
        return self

    def __exit__(self, *_error) -> None:
        self._done.set()
        self._thread.join()

    def _follow(self) -> None:
        rest = ""
        with open(self._path, encoding="utf-8", errors="replace") as file:
            while True:
                last = self._done.wait(_POLL_SECONDS)
                *lines, rest = (rest + file.read()).split("\n")
                if news := records(lines):
                    self.records += news
                    self._tell(news)
                if last:
                    return


def _worktree_sources(root: pathlib.Path) -> list[str]:
    """An agent's worktree runs on its project's Python: a project installed there in editable
    mode would test the user's files rather than the agent's, unless the worktree's come first."""
    if worktree_owner(root) is None:
        return []
    return [str(folder) for folder in (root / "src", root) if folder.is_dir()]


def reporter_env(core: Core) -> dict[str, str]:
    """What lets the project's pytest load `candide_pytest`, beside the project's own paths."""
    paths = [
        *_worktree_sources(core.workspace.root),
        python_env(core).get("PYTHONPATH") or os.environ.get("PYTHONPATH", ""),
        str(_REPORTER),
    ]
    return {"PYTHONPATH": os.pathsep.join(filter(None, paths))}


def _env(core: Core, report: pathlib.Path) -> dict[str, str]:
    return {**reporter_env(core), "CANDIDE_PYTEST_REPORT": str(report)}


def _short_enough(ids: list[str]) -> list[str]:
    """The tests, or the files they are in when their names are too long for one command."""
    return ids if sum(map(len, ids)) < _MAX_IDS_CHARS else list(dict.fromkeys(map(file_of, ids)))


def _ids(record: dict) -> list[str]:
    if record["kind"] == "found":
        return [id for id, _path, _line in record["tests"]]
    return [record["id"]] if "id" in record else []


def _problem(finished: Finished, told: list[dict], python: str) -> str:
    if any("No module named pytest" in line for line in finished.lines) and not told:
        return f"pytest is not installed for {python}"
    if finished.cancelled:
        return ""
    if finished.exit_code in _FAILED_START or not told:
        said = [line for line in finished.lines if line.strip()]
        errors = [line for line in said if "error:" in line.lower()]
        return f"pytest could not run: {(errors or said or ['it said nothing'])[-1].strip()}"
    return ""


def _told(test: Test) -> str:
    path, line = test.failed_at or (test.path, test.line)
    return f"{test.id}: {test.message} ({path}:{line + 1})"


def refuse_option(id: str) -> None:
    if id.startswith("-"):
        raise ValueError(f"{id!r} is an option, not a test")


def has_tests(files: list[str]) -> bool:
    return any(_TEST_FILE.fullmatch(pathlib.PurePosixPath(file).name) for file in files)


def activate(core: Core):
    return PytestPlugin(core).stop
