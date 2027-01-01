"""The Tests panel: the project's tests with their last results, run from here or from the Run menu.
Meson or CMake runs them in a project of theirs, unless its build folder declares none; else pytest does. Both show when the project
says how its pytest runs, and the build does not run it. Cargo's, Go's and
Node's show with pytest's: a Python package written in Rust has both. The runs go through the window's build worker, one at a time; results are posted back."""

from __future__ import annotations

import itertools
import shlex
from collections.abc import Callable

from candide.core.ansi import strip_ansi
from candide.core.build_system import COMPILED, COUNT_LINES, SET_UP, TOOLCHAINS, TRIED
from candide.core.files import project_text
from candide.core.imports_read import imported, text_of
from candide.core.trust import Trust
from candide.core.workspace import is_vendored
from candide.core.wrapping import wraps
from candide.plugins.build_model import BuildModel, python_modules, runs_pytest
from candide.plugins import cargo_tests, go_tests, hdl_cocotb, node_tests
from candide.plugins.cargo_tests import doc_place
from candide.plugins.compiler_output import shown
from candide.plugins.hdl_project import FILE as FPGA_FILE
from candide.plugins.node_project import FILE as NODE_FILE
from candide.plugins.pytest_model import Test, Tests, at_line, passed_since, section_of, under, written_at
from candide.plugins.pytest_tests import CHANNEL, is_configured
from candide.plugins.run import language_of_build
from candide.plugins.tests_left_out import tests_option
from candide.ui.offers import Offer
from candide.ui.meson_tests import TIMED_OUT, as_tests, suites_of
from candide.ui.tests_view import SUITE, summary

PANEL = "tests"
UNTIL_IT_FAILS, NO_LIMIT, WATCHED = "Run Until It Fails", "Run Without Its Time Limit", "Find Memory Errors"
BROKE = "Find the Commit That Broke It"
_REPEAT = 100  # times at most
_REPEATED = ("meson", "cmake")  # whose tests can
MENU = ["Run", UNTIL_IT_FAILS, "Debug", "Profile", "Open", "-", "Copy name", "Copy error"]
BUILD_MENU = ["Run", "-", "Copy name", "Copy error"]
ASK = "Ask an agent\u2026"
_COMMANDS = {"meson": "meson test -C {folder} {id}", "cmake": "ctest --test-dir {folder} -R {id}", "fpga": "fpga.test_one {id}"}
_COMMAND_OF = {"cargo": cargo_tests.command_of, "go": go_tests.command_of, "node": node_tests.command_of, "make": lambda _id: "make check"}
_FROM_SOURCES = (*TOOLCHAINS, "platformio")  # whose tests are read from the sources, at the lines they are written on
_BUILD, _PYTEST = "build", "pytest"  # who has tests
_MOST_READ = 20  # of the files of tests, for what they import
_MOST_BUILD_FILES = 500  # read on the window's thread: small ones, up to the first that names the option
NO_TESTS = "This project has no test Candide can run"
_NO_BUILD_FOLDER = "Set up a build folder to see the project's tests."
_NO_BUILD_TEST = "The build folder has no test."
_NO_TEST_OF = {
    "cargo": "No test: a function with #[test].",
    "go": "No test: a function TestName in a file _test.go.",
    "make": "No test: the Makefile has no \u201ccheck\u201d nor \u201ctest\u201d.",
    "node": "No test: package.json has no \u201ctest\u201d script.",
    "fpga": "No test bench yet: Run > New Test Bench writes a first one.",
    "platformio": "No test: a RUN_TEST(name) in a source of a folder test/test_*.",
}
_LEFT_OUT = "tests.left_out"  # an offer's
_BROKE_OFFER = "breaking"  # an offer's: the commit that broke a test
_NO_PLACE = "The build does not tell which lines a test is: run it from the Tests panel"


class TestsSide:
    """Held by the window, `w`: its tests_* fields."""

    __test__ = False

    def __init__(self, window, copy):
        self.w = window
        self._system: str | None = None
        self._pytest = self._follows_pytest = False
        self._model: BuildModel | None = None
        self._build_tests: Tests = {}
        self._seen: dict[str, tuple[object, Tests]] = {}  # by who has them: of which folder, and their results then
        self._copy = copy
        self._simulates = False
        self._running = 0
        self._last: list[str] | None = None  # what the user ran last; None: all of them
        self._wanted_again = False  # a file was saved while tests ran
        self._looking = False  # pytest is asked for the tests, none runs
        self._looked = False  # by itself, when the panel was first shown
        self._configured = False
        self._unfolded: set[int] = set()  # groups opened for a failure: the user may fold them again
        source = window.tests_source
        source.run, source.open = lambda key: self.run([key]), self._open
        window.tests_rows.observe_activate(source.activate)
        window.tests_menu.on_open(self._menu)
        window.tests_menu.on_choice(self._chosen)
        window.tests_failed_only.observe(lambda _on: self.refresh())
        for button, act in (
            (window.tests_run, lambda: self.run()),
            (window.tests_run_failed, self.run_failed),
            (window.tests_find, lambda: self._start("tests.find")),
            (window.tests_stop, self.stop),
        ):
            button.observe(lambda _clicks, act=act: act())
        self._unsubscribers = [window.core.output.observe(self._output_arrived)]
        self._show_running()

    def run_by(self, system: str | None, by_pytest: bool) -> None:
        """Who has tests: the build system, None for one without any, and pytest."""
        if (system, by_pytest) == (self._system, self._pytest):
            return
        self._system, self._pytest = system, by_pytest
        self._configured = by_pytest and system in SET_UP and is_configured(self.w.core.workspace.root)
        if by_pytest and not self._follows_pytest:
            self._follows_pytest = True
            self._follow_pytest()

    def _follow_pytest(self) -> None:
        window = self.w
        self._unsubscribers.append(window.core.tests.observe(lambda: window._post(self.refresh)))
        if window.core.breaking is not None:
            self._unsubscribers.append(window.core.breaking.observe(self._broke))
        window.layout.observe_shown(self._panels_shown)
        window.core.builder.submit(window.core.settled.wait).add_done_callback(lambda _done: window._post(lambda: self._panels_shown(window.layout.shown)))

    def close(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()

    def _output_arrived(self, event) -> None:
        if event.channel == CHANNEL and event.kind != "lines":  # also a run of an agent or another window
            self.w._post(self._show_running)

    def _panels_shown(self, names: list[str]) -> None:
        """The first look at the panel finds pytest's tests: that runs the project's code, so in a trusted folder only."""
        if self._has_both and not self._is_built:
            return
        if self._looked or PANEL not in names or _PYTEST not in self._runners() or self._is_running() or self.w.core.tests.known():
            return
        self._looked = True
        if Trust().trusts(self.w.core.workspace.root):
            self._start("tests.find")

    def _is_running(self) -> bool:
        return self._running > 0 or bool(self.w.core.output.running_on(CHANNEL))

    def build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.tests_idle, lambda: (
                            vb.widget(w.tests_run), vb.widget(w.tests_run_failed),
                            vb.visible_if(w.tests_by_pytest, lambda: vb.widget(w.tests_find)),
                        )),
                        vb.visible_if(w.tests_busy, lambda: vb.widget(w.tests_stop)),
                    )
                ),
                vb.hstack(
                    lambda: (
                        vb.widget(w.tests_failed_only),
                        vb.widget(w.tests_on_save),
                        vb.visible_if(w.tests_counted, lambda: vb.widget(w.tests_coverage)),
                    )
                ),
                vb.widget(w.tests_summary),
                w._failures.line(vb, "tests"),
                vb.tree(w.tests_rows, detail=False, filter=True),
                vb.context_menu(w.tests_menu),
            )
        )

    def build_changed(self, model: BuildModel | None) -> None:
        """The active build folder, its tests or their results changed."""
        same_folder = model is not None and self._model is not None and model.folder == self._model.folder
        self._build_tests = as_tests(model, self._build_tests if same_folder else {}, self.w.core.workspace.root)
        self._model = model
        self._simulates = self._system == "fpga" and model is not None and self._has_simulations([test.path for test in model.tests if test.path])
        self.refresh()
        self._panels_shown(self.w.layout.shown)

    def _has_simulations(self, paths: list[str]) -> bool:
        """That pytest does not run: it does those of designs in Python."""
        return any(not path.endswith(".py") for path in paths) or bool(hdl_cocotb.are_tests(self.w.core.workspace.root, paths))

    def _runners(self) -> tuple[str, ...]:
        """Who has tests to show."""
        declares_none = self._model is not None and not self._model.tests
        only_found = self._system == "fpga" and not self._simulates and not (self.w.core.workspace.root / FPGA_FILE).is_file()  # among a Python project's own tests
        if self._system is None or ((declares_none or only_found) and self._pytest):
            return (_PYTEST,)
        return (_BUILD, _PYTEST) if (self._system in _FROM_SOURCES or self._simulates or self._has_both) and self._pytest else (_BUILD,)

    @property
    def _has_both(self) -> bool:
        """The build's tests, and pytest's that the build does not run."""
        return self._configured and (self._model is None or not runs_pytest(self._model))

    @property
    def _is_built(self) -> bool:
        """The modules that pytest's tests import, those the build makes."""
        return self._model is not None and all(module.is_file() for module in python_modules(self._model))

    def _tests_of(self, runner: str) -> Tests:
        return self._build_tests if runner == _BUILD else self.w.core.tests.known()

    def _known(self) -> Tests:
        return {id: test for runner in self._runners() for id, test in self._tests_of(runner).items()}

    def _by_build(self, id: str) -> bool:
        """Whether the build runs the test, the file or the group `id`."""
        runners = self._runners()
        return runners == (_BUILD,) or (_BUILD in runners and any(under(test, id) for test in self._build_tests))

    def _summary(self, tests: Tests) -> str:
        if _BUILD in self._runners() and not tests:
            nothing = _NO_TEST_OF.get(self._system, _NO_BUILD_TEST)
            return _NO_BUILD_FOLDER if self._model is None and self._system != "fpga" else nothing
        return summary(tests.values(), "" if not self._is_running() else "Looking for tests" if self._looking else "Running")

    def _menu(self) -> list[str]:
        if self.w.tests_rows.selected is None:
            return []
        test = self._selected_test()
        ask = ["-", ASK] if test is not None and test.bad and self.w._failures.can_ask else []
        if not self._by_build(self.w.tests_source.key_of(self.w.tests_rows.selected)):
            return MENU + ([BROKE] if self._can_find_broke(test) else []) + ask
        tools = [] if test is None or doc_place(test.id) else ["Debug", "Profile"] if self._system in COMPILED else ["Debug"] if self._system == "node" else []
        watched = [WATCHED] if tools and self._system in SET_UP and self.w._watched_runs.has_valgrind() else []
        place = ["Open"] if test is not None and test.path else []
        again = [UNTIL_IT_FAILS] if self._system in _REPEATED else []
        slow = [NO_LIMIT] if self._system == "meson" and test is not None and test.message.startswith(TIMED_OUT) else []
        return ["Run", *slow, *again, *tools, *watched, *([BROKE] if self._can_find_broke(test) else []), *place, *BUILD_MENU[1:], *ask]

    def _selected_test(self) -> Test | None:
        """None on a row that groups several."""
        source, node = self.w.tests_source, self.w.tests_rows.selected
        test = None if node is None else source.test_of(node)
        return test if test is not None and source.key_of(node) == test.id else None

    def _can_find_broke(self, test: Test | None) -> bool:
        """One test that failed, in a repository the user trusts: its older commits may be tried in a copy. A test of Meson's,
        CMake's, Cargo's, Go's or Node's too, and then the one of each commit."""
        if test is None or not test.bad or self.w._git.git is None or doc_place(test.id):
            return False
        if self._system == "node" and (test.path == NODE_FILE or test.path.endswith(f"/{NODE_FILE}")):
            return False  # a package whose `test` is a script Candide does not read: no one test of it to run
        return not self._by_build(test.id) or self._system in TRIED

    def _ask_about(self, test: Test) -> None:
        output = test.message
        if not self._by_build(test.id):
            last = self.w.core.output.last(CHANNEL)
            printed = [] if last is None else map(strip_ansi, last[1])
            output = section_of(printed, test.id) or test.message
        self.w._failures.ask_about(test.id, self._command_of(test.id), output)

    def _command_of(self, id: str) -> str:
        if not self._by_build(id):
            return f"python -m pytest {shlex.quote(id)}"
        if typed := next((test.typed for test in self._model.tests if test.name == id), ""):
            return typed
        if self._system in _COMMAND_OF:
            return _COMMAND_OF[self._system](id)
        folder = shlex.quote(shown(self._model.folder, self.w.core.workspace.root))
        return _COMMANDS[self._system].format(folder=folder, id=shlex.quote(id))

    def _note_passed(self, runner: str) -> None:
        tests, whose = self._tests_of(runner), self._model.folder if runner == _BUILD and self._model is not None else runner
        before, self._seen[runner] = self._seen.get(runner), (whose, tests)
        if before is not None and before[0] == whose and (passed := passed_since(before[1], tests)):
            self.w._failures.tests_passed("build" if runner == _BUILD else CHANNEL, [self._command_of(id) for id in passed])

    def refresh(self) -> None:
        w, runners, tests = self.w, self._runners(), self._known()
        for runner in runners:
            self._note_passed(runner)
        by_name = self._system != "fpga" and self._system not in _FROM_SOURCES
        w.tests_by_pytest.value = _PYTEST in runners
        w.tests_counted.value = _PYTEST in runners or self._system in COUNT_LINES
        w.tests_source.show(tests, w.tests_failed_only.value, flat=self._build_tests if by_name and (runners == (_BUILD,) or self._has_both) else (), suites=suites_of(self._model))
        w.tests_rows.refresh()
        failed = set(w.tests_source.failed_groups())
        if failed - self._unfolded:
            w.tests_rows.expand_all(sorted(failed - self._unfolded))
        self._unfolded = failed
        w.tests_summary.value = self._summary(tests)

    def run(self, ids: list[str] | None = None, **how) -> None:
        """`ids`: tests, files or groups of them; all of them without. `how`: `repeat` or `time_limit`, for who has them."""
        self._last = ids
        ids = None if ids is None else [name for id in ids for name in self.w.tests_source.names_of(id)]
        asked = {runner: None if ids is None else [id for id in ids if self._by_build(id) == (runner == _BUILD)] for runner in self._runners()}
        asked = {runner: chosen for runner, chosen in asked.items() if chosen != []}
        if self._has_both and self._model is not None and _PYTEST in asked:  # `meson test` makes only what its own tests need
            self._start(f"{self._system}.build", then=lambda: self._run_asked(asked, how))
        else:
            self._run_asked(asked, how)

    def _run_asked(self, asked: dict[str, list[str] | None], how: dict[str, object]) -> None:
        for runner, chosen in asked.items():
            coverage = {"coverage": self.w.tests_coverage.value} if runner == _PYTEST or self._system in COUNT_LINES else {}
            if runner == _BUILD:
                self._run_built(chosen, coverage | how)
            else:
                self._start("tests.run", ids=chosen, **coverage, **how)

    def _run_built(self, names: list[str] | None, how: dict[str, object]) -> None:
        if self.w._meson.has_folder(lambda: self._run_built(names, how)):
            self._start(f"{self._system}.test", names=names, **how)

    def saved(self, paths: list[str]) -> None:
        """By the user. When the box is ticked, what ran last runs again: after the run that goes on, if one does."""
        if not self.w.tests_on_save.value or not self._known() or all(wraps(path, "prose") for path in paths):
            return
        if self._is_running():
            self._wanted_again = True
        else:
            self.run(self._last)

    def run_failed(self) -> None:
        failed = [test.id for test in self._known().values() if test.bad]
        if self._runners() == (_PYTEST,):
            self._last = failed or None
            self._start("tests.run_failed")
        elif failed:
            self.run(failed)
        else:
            self.w.status.value = "No failed test to run again"

    def run_at_caret(self) -> None:
        if (id := self._at_caret()) is not None:
            self.run([id])

    def debug_at_caret(self) -> None:
        if (id := self._at_caret()) is not None:
            self._debug(id)

    def stop(self) -> None:
        self._wanted_again = False
        for runner in self._runners():  # on the command worker: the build worker is running them
            self.w._run_command(f"{self._system}.cancel" if runner == _BUILD else "tests.stop")

    def _debug(self, id: str) -> None:
        if self._by_build(id):
            self.w._debug.start(language_of_build(self.w.core), "debug.build_test", {"name": id})
            return
        self.w._debug.start(self.w.core.languages.get("python"), "debug.test", {"id": id})

    def _start(self, command: str, then: Callable[[], None] = lambda: None, **arguments) -> None:
        """`then`: once it worked."""
        self._running += 1
        self._looking = command == "tests.find"
        self._show_running()
        future = self.w._run_command(command, worker=self.w.core.builder, **arguments)
        again = lambda: self._start(command, then, **arguments)  # noqa: E731
        future.add_done_callback(lambda done: self.w._post(lambda: self._ended(done, again, then)))

    def _ended(self, done, again, then) -> None:
        self._running -= 1
        self._looking = False
        self._show_running()
        result = None if done.cancelled() or done.exception() else done.result()
        if getattr(result, "exit_code", 1) == 0:
            then()
        if self.w._python is not None and (missing := getattr(result, "missing", "")):
            self.w._python.offer_package(missing, again)
        if getattr(result, "out_of_memory", False):
            self.w._meson.lacked_memory(again)
        if self.w._python is not None and (modules := getattr(result, "not_found", ())):
            self.w._python.lacks("The tests need", modules, again, imports=self._imports)
        self._offer_own_tests()
        if self._system == "fpga" and (failed := getattr(result, "failed_tests", ())):
            self.w._waves.show(failed[0])

    def _imports(self) -> tuple[str, ...]:
        """What the files of pytest's tests import."""
        root = self.w.core.workspace.root
        files = list(itertools.islice(dict.fromkeys(root / id.partition("::")[0] for id in self.w.core.tests.known()), _MOST_READ))
        return imported(map(text_of, files), dict.fromkeys([root, root / "src", *(file.parent for file in files)]))

    def _offer_own_tests(self) -> None:
        """After tests ran: the user wants them, and the build may leave the project's own out."""
        left_out = tests_option(self._model, str(self.w.core.workspace.root), self._declares) if self._system in SET_UP and self._model is not None else None
        if left_out is None:
            self.w._offers.withdraw(_LEFT_OUT)
            return
        text = f"The project's own tests are not in this build: its option {left_out[0]} is off."
        self.w._offers.make(Offer(_LEFT_OUT, text, "Turn it on and run them", lambda: self._bring_in(*left_out), first=True))

    def _declares(self, option: str) -> bool:
        """Whether the project's own CMake files name the option; what Meson says of its options is enough."""
        if self._system != "cmake":
            return True
        workspace, texts = self.w.core.workspace, self.w.core.documents.texts()
        ours = (path for path in workspace.files() if path.endswith(("CMakeLists.txt", ".cmake")) and not is_vendored(path))
        return any(option in (project_text(workspace.root, texts, path) or "") for path in itertools.islice(ours, _MOST_BUILD_FILES))

    def _bring_in(self, option: str, value: str) -> None:
        self._start(f"{self._system}.configure_all", then=self.run, values={option: value})

    def _broke(self, name: str, found) -> None:
        """Found on the thread that ran the commits: the offer is made on the logic thread."""
        self.w._post(lambda: self._offer_broke(name, found))

    def _offer_broke(self, name: str, found) -> None:
        """One line offers the commit that broke the test; nothing found is already said in the status bar."""
        if not found.broke:
            self.w._offers.withdraw(_BROKE_OFFER)
            return
        sha = found.broke[0].sha
        # A build names its test whole; pytest's name begins with the file it is in.
        test = name if self._by_build(name) else name.rpartition("::")[2]

        def show() -> None:
            self.w._git.log.show_commit(sha)

        self.w._offers.make(Offer(_BROKE_OFFER, f"{test}: {found.said}", "Show Commit", show, "Dismiss", kept=False, first=True))

    def _show_running(self) -> None:
        running = self._is_running()
        self.w.tests_busy.value = running
        self.w._rings.set("tests", "panel", running)
        self.w.tests_idle.value = not running
        self.refresh()
        if self._wanted_again and not running:
            self._wanted_again = False
            self.run(self._last)

    def _at_caret(self) -> str | None:
        runners = self._runners()
        here = self.w._caret_line()
        by_pytest = _PYTEST in runners and here is not None and here[0].endswith(".py")
        if _BUILD in runners and self._system not in (*_FROM_SOURCES, "fpga") and not by_pytest:
            self.w.status.value = _NO_PLACE
            return None
        id = None if here is None else self._simulated_at(*here) or self.written_at(*here) or at_line(self._known().values(), *here)
        if id is None:
            more = ": \u201cFind\u201d in the Tests panel looks for new ones" if _PYTEST in runners else ""
            self.w.status.value = f"No known test at the caret{more}"
        return id

    def _simulated_at(self, path: str, line: int) -> str | None:
        """All the cases of a test for the simulator, in a project for an FPGA."""
        id = at_line(self._build_tests.values(), path, line) if self._system == "fpga" else None
        return id and hdl_cocotb.test_of(id)

    def written_at(self, path: str, line: int) -> str | None:
        """pytest's test in the text of `path` as it is now, found by the panel or not."""
        return written_at(self.w._open_text(path), path, line) if path.endswith(".py") and _PYTEST in self._runners() else None

    def _chosen(self, label: str) -> None:
        source, node = self.w.tests_source, self.w.tests_rows.selected
        if node is None:
            return
        if label == "Run":
            self.run([source.key_of(node)])
        elif label == UNTIL_IT_FAILS:
            self.run([source.key_of(node)], repeat=_REPEAT)
        elif label == NO_LIMIT:
            self.run([source.key_of(node)], time_limit=False)
        elif label == "Debug":
            self._debug(source.key_of(node))
        elif label == "Profile":
            profile = self.w._profile.profile_build_test if self._by_build(source.key_of(node)) else self.w._profile.profile_test
            profile(source.key_of(node))
        elif label == WATCHED:
            self.w._watched_runs.check_test(source.key_of(node))
        elif label == "Open" and (test := source.test_of(node)) is not None:
            self.w._go_to_line(test.path, 0 if source.is_file(node) else test.line)
        elif label == ASK and (test := self._selected_test()) is not None:
            self._ask_about(test)
        elif label == "Copy name":
            self._copy(source.key_of(node).removeprefix(SUITE))
        elif label == "Copy error":
            self._copy(source.message_of(node))
        elif label == BROKE:
            self.w._run_command("tests.find_breaking_commit", worker=self.w.core.builder, name=source.key_of(node))

    def _open(self, test: Test) -> None:
        """Where it failed, else where it is written; a test of Meson, CMake or a simulator that did not say runs."""
        if test.failed_at is None and self._system not in _FROM_SOURCES and self._by_build(test.id):
            self.run([test.id])
            return
        self.w._go_to_line(*(test.failed_at or (test.path, test.line)))
