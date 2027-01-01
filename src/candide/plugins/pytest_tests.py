"""Running the project's pytest tests with the project's Python: all, some or the failed ones.
Results arrive while pytest runs (`candide_pytest` writes them to a file read here), and become
facts: the Tests panel, the Problems panel and the Trends tab read them."""

from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, replace

from candide.core.ansi import OWN_COLOURS, strip_ansi
from candide.core.build_system import SET_UP, TOOLCHAINS, WITH_TESTS, build_system
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core import packages_named
from candide.core.python_env import pyproject_of, read_project
from candide.core.python_folder import python_folder
from candide.core.trust import Trust
from candide.core.workspace import is_vendored, project_python, template_folder, vendored_folders, worktree_owner
from candide.plugins import coverage_model, pytest_places
from candide.plugins.build_model import shown_path
from candide.plugins.hdl_cocotb import are_tests
from candide.plugins.hdl_project import VERILOG, VHDL, language_of
from candide.plugins.meson_jobs import Finished, Jobs, said_of_runs
from candide.plugins.maturin import rust_modules
from candide.plugins.pytest_model import (
    FAILURES, SOURCE, Test, counts, fact_of, file_of, from_facts, modules_not_found, problems, records, reported, without_gone,
)
from candide.plugins.pytest_settings import django_env, imported_in_one_python, named_as_tests, python_files_option, text_of
from candide.plugins.run import built_first, python_env

CHANNEL = "tests"
_LOGGER = logging.getLogger(__name__)
_OTHER_AST = re.compile(r"required field \"\w+\" missing from \w+|module 'ast' has no attribute|No module named 'imp'")
_TEST_FOLDERS = ("tests", "test")
COVERAGE_SOURCE = "pytest.coverage"
FIND_CHANNEL = "tests.find"  # in no panel: thousands of names
_PYTEST_SECTION = re.compile(r"^\[(?:tool:)?pytest\]", re.MULTILINE)
_REPORTER = pathlib.Path(__file__).parent.parent / "pytest_reporter"
_PLACES = _REPORTER / "candide_places.py"  # runs pytest in each place, in the project's Python
_ANNOUNCED = re.compile(r"── (.+) ──")  # says which place runs now, and is that of the place "" as "."
_PATH_AT_START = re.compile(r"(\S+?):\d")
_COLOURS = re.compile(r"\x1b\[[0-9;]*m")
_GOING_ON = ["--continue-on-collection-errors"]  # one broken file must not hide the others
_PROJECT_FILES = ("pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini")
_USUAL_NAME = re.compile(r"(test_.*|.*_test|conftest)\.py")
_POLL_SECONDS = 0.25
_ENDS_SECONDS = 3.0  # a search that was cancelled
_SETTLE_SECONDS = 1.0  # a save, or an agent's edits, before the changed files are looked at
_MAX_IDS_CHARS = 20_000  # Windows refuses a command line over 32 767 characters
_TOLD = 20  # failures described in a command's answer
_NEWER = "pytest>=7"  # which gets the newest that this Python takes
_DJANGO_ERRORS = ("ImproperlyConfigured", "AppRegistryNotReady")  # what Django's tests fail with, without pytest-django
_OLDER = "pytest<9"  # which took `path` and `startdir` out of what it gives to a hook
_NEEDS = {
    _OLDER: "A conftest.py of the project is written for a pytest before 9, newer in {}",
    _NEWER: "The pytest of {} is too old for this Python",
    "pytest": "pytest is not installed for {}",
    "pytest-cov": "Coverage needs pytest-cov, which is not installed for {}",
    "pytest-django": "The tests of a Django project need pytest-django, which is not installed for {}",
}
_REQUIRED = "ERROR: Missing required plugins: "
_PLUGIN = re.compile(r"[A-Za-z0-9][\w-]{0,60}", re.ASCII)
_OF_OLD_HOOKS = re.compile(r"Argument\(s\) \{'(?:path|startdir)'(?:, '(?:path|startdir)')?\} are declared in the hookimpl but can not be found in the hookspec")
_INTERNAL = re.compile(r"INTERNALERROR> (.*)")
_FRAME = re.compile(r'\s*File "([^"\n]+)", line (\d+)')
_FAILED_START = (3, 4)  # pytest's internal error, and options it refuses


@dataclass(frozen=True)
class TestRun:
    __test__ = False

    exit_code: int
    cancelled: bool
    seconds: float
    summary: str
    failures: tuple[str, ...] = ()  # "id: message (file:line)", the first ones
    coverage: float | None = None  # percentage of the lines run, when asked for
    problem: str = ""  # why pytest could not run
    missing: str = ""  # the package it needs, when that is why
    not_found: tuple[str, ...] = ()  # the modules some of the tests failed without
    elsewhere: str = ""  # when pytest has none: what runs the tests of the build
    runs: int = 0  # how many times tests that were to repeat did; 0 when they were not
    partial: str = ""  # a place of several whose pytest did not start, while the others ran

    def __str__(self) -> str:
        """One line for the status bar."""
        if self.problem:
            return ". ".join(filter(None, [self.problem, self.elsewhere]))
        ending = "stopped" if self.cancelled else f"in {self.seconds:.1f} s"
        covered = "" if self.coverage is None else f", {self.coverage:.0f} % of the lines run"
        lacking = f". Not installed: {', '.join(self.not_found)}" if self.not_found else ""
        elsewhere = f". {self.elsewhere}" if self.elsewhere else ""
        runs = f", {said_of_runs(self.runs, bool(self.failures))}" if self.runs else ""
        partial = f". {self.partial}" if self.partial else ""
        return f"{self.summary or 'no tests'}{covered}{runs} ({ending}){lacking}{elsewhere}{partial}"


class PytestPlugin:
    def __init__(self, core: Core):
        self._core = core
        self._jobs = Jobs(core.runner, core.output, channel=CHANNEL)
        self._lock = threading.Lock()  # around _tests and _stale
        self._stale: set[str] = set()  # test files changed since they were looked at
        self._look_soon: threading.Timer | None = None
        self._searches: set[threading.Thread] = set()  # that run by themselves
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
        self._unwatch = core.workspace.observe(self._files_changed)

    def close(self) -> None:
        self._unwatch()
        with self._lock:
            if self._look_soon is not None:
                self._look_soon.cancel()
            self._stale = set()
            searches = self._searches - {threading.current_thread()}
        self.stop()
        for search in searches:
            search.join(_ENDS_SECONDS)  # what it found is written before the project's facts are closed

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
        return self._find(())

    def _find(self, files: tuple[str, ...]) -> TestRun:
        return self._pytest(["--collect-only", "-q"], files, FIND_CHANNEL)

    def _files_changed(self, paths: set[str]) -> None:
        """Test files changed: their tests are looked for again, once the user has asked for the
        tests here, in a folder they trust (pytest imports the files)."""
        changed = {path for path in paths if path.endswith(".py")}
        if not changed or not self.known() or not Trust().trusts(self._core.workspace.root):
            return
        if not (changed := set(filter(named_as_tests(self._core.workspace.root), changed))):
            return
        with self._lock:
            self._stale |= changed
            if self._look_soon is not None:
                self._look_soon.cancel()
            self._look_soon = threading.Timer(_SETTLE_SECONDS, self._look_again)
            self._look_soon.daemon = True
            self._look_soon.start()

    def _look_again(self) -> None:
        search = threading.current_thread()
        with self._lock:
            files, self._stale = sorted(self._stale), set()
            self._searches.add(search)
        try:
            self._look_at(files)
        finally:
            with self._lock:
                self._searches.discard(search)

    def _look_at(self, files: list[str]) -> None:
        root = self._core.workspace.root
        not_ours = _of_a_simulator(root, self._core.own_files())
        there = [file for file in files if (root / file).is_file() and file not in not_ours]
        gone = set(files) - set(there)
        if gone:
            self._forget(gone)
        some = tuple(there) if sum(map(len, there)) < _MAX_IDS_CHARS else ()  # else a whole new search
        if there and self._find(some).cancelled:  # another search replaced this one
            with self._lock:
                self._stale |= set(there)  # looked at with the next change

    def _forget(self, files: set[str]) -> None:
        with self._lock:
            before = self._tests
            self._tests = {id: test for id, test in before.items() if file_of(id) not in files}
        self._keep({test.path for id, test in before.items() if file_of(id) in files}, self.known())
        self._changed()

    def run(self, ids: list[str] | None = None, coverage: bool = False, repeat: int = 1) -> TestRun:
        """Run pytest tests, given as pytest names them: a folder, a file, `file::Class` or
        `file::test`; all of them without `ids`. The failures are in the answer and in Problems.
        `coverage`: also tell which lines they ran (it needs pytest-cov): editors colour their
        line numbers, and facts of kind "coverage" hold them. `repeat`: up to that many times, one after another, until a
        test fails: for one that fails now and then."""
        chosen = tuple(ids or ())
        for id in chosen:
            refuse_option(id)
        return self._pytest([], chosen, CHANNEL, coverage, repeat)

    def run_failed(self) -> TestRun:
        """Run again the pytest tests that failed last time they ran."""
        failed = [test.id for test in self.known().values() if test.bad]
        if not failed:
            return TestRun(0, False, 0.0, "", problem="No failed test to run again")
        return self.run(_short_enough(failed))

    def stop(self) -> str:
        """Stop the running tests; the results so far are kept. Also the search for the commit that broke one."""
        searching = self._core.breaking is not None and self._core.breaking.stop()
        return "stopped" if self._jobs.cancel_all() or searching else "Nothing is running"

    def _pytest(
        self, options: list[str], chosen: tuple[str, ...], channel: str, coverage: bool = False, repeat: int = 1
    ) -> TestRun:
        root = self._core.workspace.root
        python = str(project_python(root))
        files = self._test_files()
        places = self._places(files)
        running = pytest_places.shared_out(places, chosen)
        with tempfile.TemporaryDirectory(prefix="candide-tests-") as folder:
            where = pathlib.Path(folder)
            report = where / "report.jsonl"
            report.touch()
            env = _env(self._core, report)
            if repeat > 1:
                env["CANDIDE_PYTEST_REPEAT"] = str(repeat)
            if running:  # one Python cannot take them all: pytest runs in each place, as one run for the one who reads
                argv, title, covered = self._places_command(where, root, python, options, chosen, places, running, files, coverage)
                read = _showing_paths(root, running)
            else:
                argv, title, covered = self._one_command(where, root, python, options, chosen, coverage)
                read = None
                if coverage:
                    env["COVERAGE_FILE"] = str(where / "coverage")  # not in the project
            started = time.time()
            with _Following(report, self._merge) as following:
                finished = self._jobs.run(
                    channel, argv, root, cancellable=True, env=env, channel=channel, title=title, read=read
                )
            lines = self._covered(covered, started) if coverage else []
            told = self._ended(
                finished, following.records, chosen, python, lines, ran=channel == CHANNEL, places=places, running=tuple(running)
            )
            return replace(told, runs=_times_run(following.records)) if repeat > 1 and not told.problem else told

    def _test_files(self) -> list[str]:
        """The files of the project that hold its tests: not somebody else's code, no template of a file, and none of a simulator's."""
        root = self._core.workspace.root
        files = self._core.own_files()
        named = named_as_tests(root)
        not_ours = set(_of_a_simulator(root, files))
        return [file for file in files if named(file) and not is_vendored(file) and not template_folder(file) and file not in not_ours]

    def _places(self, files: list[str]) -> tuple[str, ...]:
        """Where pytest runs, when one Python cannot import the tests of the project: () when it can."""
        everything = self._core.own_files()
        if imported_in_one_python(self._core.workspace.root, everything):
            return ()
        return pytest_places.places(files, _packages(everything), _projects(everything))

    def _one_command(
        self, where: pathlib.Path, root: pathlib.Path, python: str, options: list[str], chosen: tuple[str, ...], coverage: bool
    ) -> tuple[list[str], str, list[tuple[str, pathlib.Path]]]:
        """The command that runs pytest once, from the opened folder, as it always did."""
        # --rootdir: else a test's name would depend on the tests asked for.
        argv = [python, "-m", "pytest", "-p", "candide_pytest", "--rootdir=.", "--color=yes", *_GOING_ON, *options]
        argv += configured_below(root)
        argv += python_files_option(root, self._core.own_files())
        if not chosen:
            argv += [f"--ignore={path}" for path in self._left_out()]
        covered: list[tuple[str, pathlib.Path]] = []
        if coverage:
            report = where / "coverage.json"
            argv += ["--cov", f"--cov-report=json:{report}", "--cov-fail-under=0"]
            covered.append(("", report))
        return [*argv, *chosen], "", covered

    def _places_command(
        self,
        where: pathlib.Path,
        root: pathlib.Path,
        python: str,
        options: list[str],
        chosen: tuple[str, ...],
        places: tuple[str, ...],
        running: dict[str, list[str]],
        files: list[str],
        coverage: bool,
    ) -> tuple[list[str], str, list[tuple[str, pathlib.Path]]]:
        """The command that runs pytest in each place, one after another, through the script of Candide."""
        common = [python, "-m", "pytest", "-p", "candide_pytest", f"--rootdir={root}", "--color=yes", *_GOING_ON, *options]
        told, covered = [], []
        for index, (place, arguments) in enumerate(running.items()):
            own = [*arguments, *python_files_option(root / place, _in_place(place, files))]
            own += [f"--ignore={path}" for path in self._ignored_below(root, place, places, all_of_it=not chosen)]
            environment = {"CANDIDE_PYTEST_PLACE": place}
            if coverage:
                report = where / f"coverage-{index}.json"
                own += ["--cov", f"--cov-report=json:{report}", "--cov-fail-under=0"]
                environment["COVERAGE_FILE"] = str(where / f"coverage-{index}")  # not in the project
                covered.append((place, report))
            told.append({"folder": place, "arguments": own, "env": environment})
        plan = where / "places.json"
        plan.write_text(json.dumps({"argv": common, "root": str(root), "places": told}), encoding="utf-8")
        return [python, str(_PLACES), str(plan)], _title(running), covered

    def _ignored_below(self, root: pathlib.Path, place: str, places: Iterable[str], all_of_it: bool) -> list[str]:
        """What a place leaves out: the other places below it, and, when `all_of_it` runs, what holds no test of the project."""
        inside = _inside(place)
        others = self._left_out() if all_of_it else []
        paths = [*others, *(other for other in places if other != place)]
        return sorted({str(root / path) for path in paths if inside(path)})

    def _left_out(self) -> list[str]:
        """What pytest would take for tests of the project, and is not."""
        root, files = self._core.workspace.root, self._core.workspace.files()
        ignored = self._core.own_files.ignored_with(filter(named_as_tests(root), files))
        return list(dict.fromkeys([*_left_out(root, files), *(path.rstrip("/") for path in ignored)]))

    def _modules_not_found(self, lines: Iterable[str]) -> tuple[str, ...]:
        return packages_named.modules_not_found(map(strip_ansi, lines), rust_modules(python_folder(self._core.workspace.root)))

    def _covered(self, covered: list[tuple[str, pathlib.Path]], started: float) -> list[Fact]:
        """The lines that the places' own reports name, each one read from the folder it ran in."""
        root = self._core.workspace.root
        told = [
            _named_from_the_place(place, coverage_model.from_coverage_py(self._core.runner.read_text(report) or ""))
            for place, report in covered
        ]
        return coverage_model.coverage_facts(
            coverage_model.together(told), root, coverage_model.texts_unchanged_since(root, started), COVERAGE_SOURCE
        )

    def _merge(self, news: list[dict]) -> None:
        with self._lock:
            for record in news:
                self._tests.update(reported(self._tests, record, self._core.workspace.root))
        self._changed()

    def _ended(
        self, finished: Finished, told: list[dict], chosen: tuple[str, ...], python: str, lines: list[Fact], ran: bool,
        places: tuple[str, ...] = (), running: tuple[str, ...] = (),
    ) -> TestRun:
        """`places`: where the project's tests run when one Python cannot take them all; `running`: those that this run asked."""
        missing = _missing(finished, told)
        if missing == "pytest" and django_env(self._core.workspace.root, self._core.own_files()):
            missing = "pytest-django"  # which brings pytest
        ends = [record for record in told if record["kind"] == "end"]
        # A place that could not start says nothing of the tests of the others: those are kept, and said apart.
        silent = [] if finished.cancelled else sorted(set(running) - {record.get("place", "") for record in ends})
        problem = _NEEDS[missing].format(python) if missing else _problem(finished, told, self._core.workspace.root, began=bool(running and ends))
        if problem:
            lacking = () if missing else _plugins_required(finished, told) or self._modules_not_found(finished.lines)  # of a conftest.py
            return TestRun(finished.exit_code, finished.cancelled, finished.seconds, "", problem=problem, missing=missing, elsewhere=self._elsewhere(), not_found=lacking)
        seen = {id for record in told for id in _ids(record)}
        through = set() if finished.cancelled else {record.get("place", "") for record in ends if not record["stopped"]}
        whole = bool(through) and through >= set(running)
        before = self.known()
        if not ran:  # a file that does not load just now keeps its tests and their results
            broken = {record["id"] for record in told if record["kind"] == "broken"}
            seen |= {id for id in before if file_of(id) in broken}
        if through:
            with self._lock:
                not_asked = set() if whole else {id for id in self._tests if pytest_places.place_of(places, file_of(id)) not in through}
                self._tests = without_gone(self._tests, seen | not_asked, chosen)
            self._changed()
        known = self.known()
        changed = seen | (before.keys() - known.keys())
        self._keep({test.path for tests in (before, known) for id, test in tests.items() if id in changed}, known)
        ended = dict.fromkeys(r["id"] for r in told if r["kind"] in ("result", "broken"))  # once each, though it repeats
        results = [known[id] for id in ended if id in known]
        if lines:
            by_file = {fact.location.path: [fact] for fact in lines}
            self._core.facts.replace_source(COVERAGE_SOURCE, by_file)
        if ran and results:
            self._core.facts.record(
                SOURCE, [*map(fact_of, results), *map(coverage_model.for_history, lines)], commit=self._core.commit(),
                complete=whole and not chosen, ok=finished.exit_code == 0, seconds=finished.seconds,
            )
        shown = results if ran else [test for id, test in known.items() if id in seen]
        failed = [test for test in results if test.bad]
        said = [line for place in silent for line in _said_in(place, running, finished.lines)]
        summary = counts(shown) if ran else f"{len(shown)} test{'s' if len(shown) != 1 else ''} found"
        return TestRun(
            finished.exit_code, finished.cancelled, finished.seconds, summary, tuple(map(_told, failed[:_TOLD])),
            coverage=coverage_model.total(lines), not_found=tuple(dict.fromkeys((
                *modules_not_found(failed, rust_modules(python_folder(self._core.workspace.root))), *self._modules_not_found(said),
            ))),
            elsewhere="" if shown else self._elsewhere(), partial=_places_problem(silent, running, finished.lines),
        )

    def _elsewhere(self) -> str:
        """Said where one who asks for the project's tests, an agent for one, got none of them."""
        system = build_system(self._core)
        model = self._core.commands.run(f"{system}.model") if system in WITH_TESTS else None
        return f"The build has {len(model.tests)} tests: {system}.test runs them" if model is not None and model.tests else ""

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
            try:
                callback()
            except Exception:
                _LOGGER.exception("an observer of the tests failed")


def _packages(files: Iterable[str]) -> set[str]:
    """The folders that an `__init__.py` makes a package: pytest imports what is in them by its name."""
    return {file.removesuffix("/__init__.py") for file in files if file.endswith("/__init__.py")}


def _projects(files: Iterable[str]) -> set[str]:
    """The folders that say how a project is made or tested; "" is the opened folder."""
    return {file.rpartition("/")[0] for file in files if file.rpartition("/")[2] in _PROJECT_FILES}


def _in_place(place: str, files: Iterable[str]) -> list[str]:
    """The files of `files` that are in `place`, named from it."""
    return list(files) if not place else [file[len(place) + 1 :] for file in files if file.startswith(f"{place}/")]


def _inside(place: str) -> Callable[[str], bool]:
    """Whether a path of the project is in `place`; every one of them is in the opened folder."""
    return lambda path: not place or path == place or path.startswith(f"{place}/")


def _named(names: Iterable[str]) -> str:
    """The names in a sentence: "a, b and c"."""
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _title(running: dict[str, list[str]]) -> str:
    """The command as a person reads it: where it runs, or in which places."""
    if len(running) == 1:
        place, arguments = next(iter(running.items()))
        command = f"cd {place} && python -m pytest" if place else "python -m pytest"
        return f"{command} {' '.join(arguments)}" if arguments else command
    return f"python -m pytest in {_named(name or '.' for name in running)}"


def _announced(line: str, places: Collection[str]) -> str | None:
    """The place that the script says runs now; a test may print a line that looks the same."""
    found = _ANNOUNCED.fullmatch(strip_ansi(line).strip())
    place = "" if found is None or found[1] == "." else found[1]
    return place if found is not None and place in places else None


def _showing_paths(root: pathlib.Path, places: Collection[str]) -> Callable[[str], list[str]]:
    """What to show of a line: the files that the pytest of a place names as the opened folder does, so that a click opens them."""
    running = ""
    there: dict[tuple[str, str], bool] = {}

    def read(line: str) -> list[str]:
        nonlocal running
        text = strip_ansi(line)
        if (announced := _announced(line, places)) is not None:
            running = announced
            return [line]
        path = _named_at_start(text)
        if not running or not path or not _there(root, running, path, there):
            return [line]
        at = _text_start(line)  # after the colour codes: the look is kept
        return [f"{line[:at]}{running}/{line[at:].replace(path, path.replace(os.sep, '/'), 1)}"]

    return read


def _named_at_start(text: str) -> str:
    """The path a line begins with, as pytest prints `tests/test_x.py:12: ...`; "" when it begins with another word."""
    match = _PATH_AT_START.match(text)
    return match[1] if match is not None else ""


def _there(root: pathlib.Path, place: str, path: str, known: dict[tuple[str, str], bool]) -> bool:
    """Whether `path` is a file of the project, in that place."""
    key = (place, path)
    if key not in known:
        known[key] = (root / place / path).is_file()
    return known[key]


def _text_start(line: str) -> int:
    """Where the words of a line begin, after the colour codes that begin it."""
    at = 0
    while (found := _COLOURS.match(line, at)) is not None:
        at = found.end()
    return at


def _named_from_the_place(place: str, lines: coverage_model.Lines) -> coverage_model.Lines:
    """Coverage names its files from the folder pytest ran in: here they come from the opened folder."""
    if not place:
        return lines
    return {(name if os.path.isabs(name) else f"{place}/{name}".replace(os.sep, "/")): value for name, value in lines.items()}


def _times_run(told: list[dict]) -> int:
    return max(Counter(record["id"] for record in told if record["kind"] == "result").values(), default=0)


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
    """What lets the project's pytest load `candide_pytest`, beside the project's own paths, and Django's settings."""
    paths = [
        *_worktree_sources(core.workspace.root),
        python_env(core).get("PYTHONPATH") or os.environ.get("PYTHONPATH", ""),
        str(_REPORTER),
    ]
    return {"PYTHONPATH": os.pathsep.join(filter(None, paths)), **built_first(core), **django_env(core.workspace.root, core.own_files())}


def _env(core: Core, report: pathlib.Path) -> dict[str, str | None]:
    return {**OWN_COLOURS, **python_env(core), **reporter_env(core), "CANDIDE_PYTEST_REPORT": str(report)}


def configured_below(root: pathlib.Path, where: pathlib.Path | None = None) -> list[str]:
    """What pytest finds by itself only in the folder it runs in. `where`: a copy of `root`, whose settings are taken."""
    folder = python_folder(root)
    if folder == root or "pytest" not in pyproject_of(folder).get("tool", {}):
        return []
    # Not the "testpaths" of that configuration: they are read as if they were in this folder.
    settings = (where or root) / folder.relative_to(root) / "pyproject.toml"
    return ["-c", str(settings), "--override-ini=testpaths="] if settings.is_file() else []


def _short_enough(ids: list[str]) -> list[str]:
    """The tests, or the files they are in when their names are too long for one command."""
    return ids if sum(map(len, ids)) < _MAX_IDS_CHARS else list(dict.fromkeys(map(file_of, ids)))


def _ids(record: dict) -> list[str]:
    if record["kind"] == "found":
        return [id for id, _path, _line in record["tests"]]
    return [record["id"]] if "id" in record else []


def _missing(finished: Finished, told: list[dict]) -> str:
    if any("No module named pytest" in line for line in finished.lines) and not told:
        return "pytest"
    if any("unrecognized arguments:" in line and "--cov" in line for line in finished.lines):
        return "pytest-cov"
    if not told and _is_too_old(finished.lines):
        return _NEWER
    if not told and any(map(_OF_OLD_HOOKS.match, map(strip_ansi, finished.lines))):
        return _OLDER
    if _lacks_pytest_django(told) and _failed_without_django_settings(told):
        return "pytest-django"
    return ""


def _plugins_required(finished: Finished, told: list[dict]) -> tuple[str, ...]:
    """Those that the project's settings require, when pytest did not start for want of them. Only names: whether one may be installed is
    for the one who offers it to say, as for a module."""
    if finished.exit_code not in _FAILED_START or told:
        return ()
    said = next((line.removeprefix(_REQUIRED) for line in map(strip_ansi, finished.lines) if line.startswith(_REQUIRED)), "")
    return tuple(name[0] for each in said.split(", ") if (name := _PLUGIN.match(each)))[:_TOLD]


def _lacks_pytest_django(told: list[dict]) -> bool:
    """The project's pytest said it, in a record of its own: it has the variable and no pytest-django."""
    return any(record.get("kind") == "lacks" and record.get("package") == "pytest-django" for record in told)


def _failed_without_django_settings(told: list[dict]) -> bool:
    """A test, or a file that does not load, failed for want of Django's settings."""
    said = (record.get("message") or "" for record in told if record.get("kind") in ("result", "broken"))
    return any(word in message for message in said for word in _DJANGO_ERRORS)


def _is_too_old(lines: Iterable[str]) -> bool:
    """A pytest that the project pins, older than the Python it is run with: it cannot make its asserts for it."""
    return any(f"_pytest{sep}assertion{sep}" in line for line in lines for sep in "/\\") and any(_OTHER_AST.search(line) for line in lines)


def _problem(finished: Finished, told: list[dict], root: pathlib.Path, began: bool = False) -> str:
    """`began`: one of several places got as far as running."""
    if finished.cancelled:
        return ""
    if stopped := _stopped_by(finished.lines, root):
        return f"pytest could not run: {stopped}"
    if (finished.exit_code in _FAILED_START and not began) or not told:
        return f"pytest could not run: {_failed_to_run(finished.lines)}"
    return ""


def _failed_to_run(lines: Iterable[str]) -> str:
    """What pytest said when it did not run: the last line about an error, else its last line."""
    said = [strip_ansi(line).removeprefix("E  ") for line in lines if line.strip()]
    errors = [line for line in said if "error:" in line.lower()]
    return (errors or said or ["it said nothing"])[-1].strip()


def _places_problem(silent: list[str], places: Collection[str], lines: Iterable[str]) -> str:
    """The places whose pytest did not start while the others ran, with what the first one said."""
    if not silent:
        return ""
    others = f" and {len(silent) - 1} more" if len(silent) > 1 else ""
    return f"pytest could not run in {silent[0] or 'the opened folder'}{others}: {_failed_to_run(_said_in(silent[0], places, lines))}"


def _said_in(place: str, places: Collection[str], lines: Iterable[str]) -> list[str]:
    """What the pytest of one place printed, `places` having run one after another."""
    said, there = [], False
    for line in lines:
        if (announced := _announced(line, places)) is not None:
            there = announced == place
        elif there:
            said.append(line)
    return said


def _stopped_by(lines: Iterable[str], root: pathlib.Path) -> str:
    """The project's file in which pytest itself ended: a script that reads its arguments as it is imported, say."""
    said = [text[1] for line in lines if (text := _INTERNAL.match(strip_ansi(line)))]
    frames = [(shown_path(place[1], root), place[2]) for line in said if (place := _FRAME.match(line))]
    places = [(path, line) for path, line in frames if not os.path.isabs(path) and not is_vendored(path) and "site-packages" not in path]
    return "{} stops it, at line {} ({})".format(*places[-1], said[-1]) if places else ""


def _told(test: Test) -> str:
    path, line = test.failed_at or (test.path, test.line)
    return f"{test.id}: {test.message} ({path}:{line + 1})"


def refuse_option(id: str) -> None:
    if id.startswith("-"):
        raise ValueError(f"{id!r} is an option, not a test")


def is_configured(root: pathlib.Path) -> bool:
    """The project says how pytest runs here."""
    folder = python_folder(root)
    if (folder / "pytest.ini").is_file() or "pytest" in pyproject_of(folder).get("tool", {}):
        return True
    return any(_PYTEST_SECTION.search(text_of(folder / name)) for name in ("setup.cfg", "tox.ini"))


def has_tests(root: pathlib.Path, files: list[str], system: str | None = None) -> bool:
    """`system`: what builds the project. Beside Meson, CMake, Cargo, Go, Node or Make, scripts with tests of their own deep in the folder are not its tests."""
    if system in (*SET_UP, *TOOLCHAINS) and not is_configured(root) and read_project(python_folder(root)) is None:
        files = [file for file in files if pathlib.PurePosixPath(file).parts[0] in _TEST_FOLDERS or "/" not in file]
    named = named_as_tests(root)
    ours = {file for file in files if (named(file) or _USUAL_NAME.fullmatch(pathlib.PurePosixPath(file).name)) and not is_vendored(file)}
    return bool(ours.difference(_of_a_simulator(root, files)))


def _left_out(root: pathlib.Path, files: list[str]) -> list[str]:
    """What pytest would take for tests of the project: somebody else's code, the templates of files, and those of a simulator."""
    return [*vendored_folders(root), *sorted({template_folder(file) for file in files} - {""}), *_of_a_simulator(root, files)]


def _of_a_simulator(root: pathlib.Path, files: list[str]) -> list[str]:
    if not any(language_of(file) in (VHDL, VERILOG) for file in files):
        return []
    named = named_as_tests(root)
    return are_tests(root, [file for file in files if named(file)])


def activate(core: Core):
    return PytestPlugin(core).close
