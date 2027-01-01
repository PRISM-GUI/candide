import concurrent.futures
import logging
import pathlib
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from candide.core import bookmarks, breakpoints, build_system, line_marks
from candide.core.agents import read_agents
from candide.core.ansi import strip_ansi
from candide.core.board import ProjectBoard
from candide.core.board_names import BoardNames
from candide.core.bookmarks import Bookmarks
from candide.core.breakpoints import Breakpoints
from candide.core.by_files import PluginsByFiles
from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.debugger import Debugger
from candide.core.documents import Documents
from candide.core.exception_filters import ExceptionFilters
from candide.core.exception_filters import read_saved as read_saved_filters
from candide.core.exception_filters import write_saved as write_saved_filters
from candide.core.facts import Facts
from candide.core.files import when_not_read
from candide.core.languages import Languages
from candide.core.memory_checks import MemoryChecks
from candide.core.output import Output
from candide.core.panels import Panels
from candide.core.plugins import load_plugins
from candide.core.own_commands import kept_commands
from candide.core.own_files import OwnFiles
from candide.core.run_options import KeptRunOptions
from candide.core.runner import LocalRunner, Runner
from candide.core.serial_port import SerialMonitor
from candide.core.settings import SettingsStore
from candide.core.snippets import kept_snippets
from candide.core.trust import Trust, user_settings
from candide.core.workspace import CompileCommands, Workspace

if TYPE_CHECKING:
    from candide.plugins.diagrams import DiagramsPlugin
    from candide.plugins.symbol_graph import SymbolGraphPlugin

_LOGGER = logging.getLogger(__name__)


NO_WINDOW = "no window is open"
_STOPS = ("run.stop", "tests.stop", "debug.stop", "micropython.cancel")  # beside what stops a build


class NoWindow(RuntimeError):
    """What was asked needs a window, and the project has none now."""

    def __init__(self) -> None:
        super().__init__(NO_WINDOW)


class Core:
    """The services a Candide workspace shares.

    Documents, the active build and plugin state change on the UI thread only;
    observers may fire on any thread; a UI observer posts to the logic thread.
    """

    def __init__(
        self,
        workspace: Workspace,
        documents: Documents,
        code_model: CodeModel,
        facts: Facts,
        panels: Panels,
        commands: Commands,
        languages: Languages,
    ):
        self.workspace = workspace
        self.documents = documents
        self.code_model = code_model
        self.facts = facts
        self.panels = panels
        self.commands = commands
        self.languages = languages
        self.plugin_failures: list[tuple[str, str]] = []
        self.plugins_by_files = PluginsByFiles(self)
        self.own_files = OwnFiles(workspace)  # without what git ignores
        # The symbol graph plugin, once loaded: the window's Symbol graph panel draws on it.
        self.symbol_graph: "SymbolGraphPlugin | None" = None
        self.module_map = None  # the module map plugin, once loaded
        self.assembler = None  # what shows the assembly of C and C++ files, the same way
        self.hdl_design = None  # an FPGA project's modules and wires, the same way
        self.chip = None  # where its last build put them on the chip, the same way
        self.board = ProjectBoard()  # the board this project is made for, said by the plugin that builds for it
        self.board_names = BoardNames()  # the names of its board's modules, which the editor reads its files with
        self.serial = SerialMonitor()
        self.board.observe(self._board_came)
        self.firmware = None  # what a microcontroller's project asks of its build (plugins/mcu.py), once its plugin is loaded
        # What setting up one of the project's folders needs in its environment; asked of the firmware's plugin even while something else is built.
        self.environment_of_source: Callable[[str], dict[str, str]] = lambda _source: {}
        self.commands_left: pathlib.Path | None = None  # the compile_commands.json that a script left in a folder of its own; looked for by a worker of the C++ plugin
        self.compile_commands: CompileCommands | None = None  # said by the build plugin of a project without build folders
        self.host: Core | None = None  # in an agent's worktree: the core of the project that opened it
        self.server_settings: dict[str, Callable[[], dict]] = {}  # what the build tells a language's server, asked at its start
        self.programs = None  # what runs a file or a target, once its plugin is loaded
        self.debug_kernel = None  # what debugs a cell of a script (DebugPlugin.kernel), the same way
        self.attach_debugger = None  # what debugs a program that is held elsewhere, as on a board (DebugPlugin.attach), the same way
        self.profiler = None  # what runs a program and says where its time went, the same way
        self.diagrams: "DiagramsPlugin | None" = None
        self.tests = None  # the pytest plugin, once loaded
        self.monitor = None  # what the programs use, once its plugin is loaded
        self.python_envs = None  # the project's Python environment, the same way
        self.agents = None
        self.workers = None  # the agents.* commands; its agents' worktrees serve them too, for sub-agents
        # A plugin's own needs for Set Up Tools: each gives its `setup.Check`s, called on a worker.
        self.tool_checks: list[Callable[[], list]] = []
        # What reads more facts when a chart needs them (its `reads`), called on a worker; True: there is more to read.
        self.fact_readers: dict[str, Callable[[], bool]] = {}
        self.local_history = None  # what the files were before; None when it cannot be kept
        self.build_environments: dict[str, Callable[[], dict[str, str]]] = {}  # by build system: what its programs run with; ValueError when none may run
        self.makers: dict[str, Callable[[str], str | None]] = {}  # by language: what Run File does with a file that is no program, None for one that is not its business
        # An image the user's Run File just made, by the path of its Dockerfile, told on the thread that made it: a window offers to run it.
        self.made_images: list[Callable[[str], None]] = []
        self.papers = None  # makes the PDF of LaTeX papers
        self.breaking = None  # finds the commit that broke a test, in a copy of the repository made elsewhere
        self.spelling = None  # finds misspelt words
        self.http = None  # sends the requests of an `.http` file, and reads their answers, the same way
        self.micropython = None  # runs files on a MicroPython board, and gets the names of its modules
        self.workflows = None  # finds mistakes in the GitHub workflows
        self.cube = None  # writes the CMake files of a project of STM32CubeIDE
        self.keil = None  # writes the CMake files of a project of Keil µVision, the same way
        self.commit_checks = None  # checks the project's files with pre-commit, as a commit would
        self.change_review = None  # what an agent and the user review together, in a trusted repository
        # The version control that is not git, which a small file describes: see core.declared_versions.
        self.versions = None
        # What Run Target runs beside what the build makes: the scripts of a package.json, each as a build_model.Target.
        self.scripts_beside: Callable[[], list] = list
        self._teardowns: list[Callable[[], None]] = []
        self.settled = threading.Event()  # clear while a window opens: long work in the background waits for it
        self.settled.set()
        self._closed = False
        self._status = ""
        self._status_observers: list[Callable[[str], None]] = []
        self.persist_dir: pathlib.Path | None = None
        self.settings = SettingsStore(workspace.root)
        self.runner: Runner = LocalRunner()
        self.output = Output()
        self.breakpoints = Breakpoints()
        self.bookmarks = Bookmarks()
        self.run_options = KeptRunOptions()
        self.own_commands = kept_commands()
        self.memory_checks = MemoryChecks()
        self.snippets = kept_snippets(user_settings() / "snippets.json")
        self.exception_filters = ExceptionFilters()
        self.debugger = Debugger()
        # The window's: (path, 0-based line) of the caret in the shown file, None without one.
        self.current_line: Callable[[], tuple[str, int] | None] = lambda: None
        # The window's, on its thread: runs a program where the user can answer it: (tab, argv, cwd, env), then who is told its
        # code once it ended, None when something else took its place. Gives what stops it. None without one.
        self.run_in_terminal: Callable[..., Callable[[], None]] | None = None
        self.window = None  # the one showing this project now, if any
        # The window's: whether the calling thread is the one that runs posted calls.
        self.on_ui_thread: Callable[[], bool] = lambda: False
        self._poster: Callable[[Callable[[], None]], None] | None = None
        # Builds and tests: their own workers, so a second Build runs (and cancels the first, in the
        # plugin) instead of queueing, and other commands never wait behind a build. The core's: they
        # go on when the window leaves.
        self.builder = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="candide-build")
        self._alone = threading.RLock()  # without a window, posted calls run one at a time all the same
        commands.command("facts.query")(self._facts_query)
        commands.command("facts.snapshot")(self._facts_snapshot)

    def set_poster(self, poster: Callable[[Callable[[], None]], None]) -> None:
        """The window's way to run a call on its logic thread."""
        self._poster = poster

    def window_left(self) -> None:
        """The window gives back what it lent the core: the project goes on without one."""
        self.window = None
        self._poster = None
        self.on_ui_thread = lambda: False
        self.current_line = lambda: None
        self.run_in_terminal = None

    def shown_file(self) -> str | None:
        here = self.current_line()
        return None if here is None else here[0]

    def post(self, call: Callable[[], None]) -> None:
        """Any thread: runs `call` on the UI thread (here and at once when there is no window)."""
        poster = self._poster
        if poster is None:
            with self._alone:
                call()
        else:
            poster(call)

    def wait_until_posted(self, seconds: float = 10.0) -> None:
        """A worker thread: until what was posted so far has run, as the choice of a build folder."""
        landed = threading.Event()
        self.post(landed.set)
        landed.wait(seconds)

    def add_teardown(self, teardown: Callable[[], None]) -> None:
        self._teardowns.append(teardown)

    def set_status(self, message: str) -> None:
        self._status = message
        for callback in list(self._status_observers):
            try:
                callback(message)
            except Exception:
                _LOGGER.exception("status observer failed")

    def observe_status(self, callback: Callable[[str], None]) -> Callable[[], None]:
        self._status_observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._status_observers:
                self._status_observers.remove(callback)

        return unsubscribe

    def run_each(self, names: tuple[str, ...]) -> list:
        """The answers of those commands there are; one that fails does not stop the others."""
        known, answers = {info.name for info in self.commands.list()}, []
        for name in names:
            if name in known:
                try:
                    answers.append(self.commands.run(name))
                except Exception:
                    _LOGGER.exception("%s failed", name)
        return answers

    def stop_work(self) -> None:
        """Ends the builds, tests, runs and debug session now rather than live until they do."""
        self.run_each((*(f"{system}.cancel" for system in build_system.names()), *_STOPS))
        self.builder.shutdown(wait=True, cancel_futures=True)

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.settled.set()
        self.stop_work()
        for teardown in reversed(self._teardowns):
            try:
                teardown()
            except Exception:
                _LOGGER.exception("plugin teardown failed")
        self.serial.close()
        self.workspace.stop()
        with self._alone:
            self._poster = lambda _call: None  # a thread that answers late has nobody to tell
            self.facts.close()

    def _board_came(self) -> None:
        if self.board.now is not None and "board.serial" not in {info.name for info in self.commands.list()}:
            self.commands.command("board.serial")(self._serial_said)

    def _serial_said(self, lines: int = 100) -> str:
        """The last lines the board wrote on its serial port, when the user opened it in the Board panel."""
        if not self.serial.device:
            raise ValueError("the serial port is closed: the user opens it in the Board panel")
        said = [strip_ansi(line) for line in [*self.serial.lines, self.serial.unfinished]][-max(1, lines):]
        return "\n".join([f"{self.serial.device}: {self.serial.state}"] * bool(self.serial.state) + said)

    def _facts_query(self, sql: str) -> list[dict]:
        """Query the facts with read-only SQL. Tables: facts (the latest), runs and fact_history
        (kept over time); views: test_results, compile_times, diagnostic_history, file_churn, hot_spots, notes,
        function_sizes, usage_history."""
        return self.facts.query(sql)

    def _facts_snapshot(self) -> int:
        """Keep the current facts, dated. Returns the run number."""
        return self.facts.snapshot(self.commit())

    def commit(self) -> str:
        """The commit checked out in the workspace; "" outside a git repository, and in a folder the
        user does not trust: git does not run there."""
        if not Trust().trusts(self.workspace.root):
            return ""
        lines: list[str] = []
        try:
            code = self.runner.run(["git", "rev-parse", "HEAD"], self.workspace.root, lines.append).wait()
        except OSError:  # no git
            return ""
        return lines[0].strip() if code == 0 and lines else ""


def open_workspace(root: pathlib.Path, host: Core | None = None, opening: bool = False) -> Core:
    """`host`: for an agent's worktree, the project that opens it; what they can share is not started twice. `opening`: a
    window is shown next, and sets `settled` once it is."""
    root = pathlib.Path(root).resolve()
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace)
    persist_dir = _persist_dir(root)
    facts = Facts(persist_dir / "facts.duckdb" if persist_dir else ":memory:")
    core = Core(
        workspace,
        documents,
        CodeModel(documents),
        facts,
        Panels(),
        Commands(),
        languages,
    )
    core.own_files.start()
    languages.count_as_code(core.settings.current.languages)
    core.persist_dir = persist_dir
    core.host = host
    if opening:
        core.settled.clear()
    if persist_dir is not None:
        core.run_options = KeptRunOptions(persist_dir / "run_options.kept")
        core.own_commands = kept_commands(persist_dir / "commands.kept")
        line_marks.keep(core.breakpoints, persist_dir / "breakpoints.kept", root, breakpoints.is_valid)
        line_marks.keep(core.bookmarks, persist_dir / "bookmarks.kept", root, bookmarks.is_valid)
        _keep_exception_filters(core.exception_filters, persist_dir / "exception_filters.kept")
    _loaded, failures = load_plugins(core)
    core.plugin_failures = [*languages.wrong, *read_agents()[1], *core.plugin_failures, *failures]
    workspace.watch()
    core.plugins_by_files.watch()
    if host is None:  # an agent's worktree is reviewed as a whole
        from candide.plugins.local_history import keep_history  # it is made of plugins

        core.local_history = keep_history(core)
    return core


def _keep_exception_filters(filters: ExceptionFilters, file: pathlib.Path) -> None:
    """Loads the project's exception filter choices, then saves them after each change."""
    filters.restore(read_saved_filters(file))
    saved = filters.to_data()
    writing = threading.Lock()

    def save() -> None:
        nonlocal saved
        with writing:
            data = filters.to_data()
            if data == saved:
                return
            try:
                write_saved_filters(file, data)
                saved = data
            except OSError:
                _LOGGER.exception("could not save the exception filters")

    filters.observe(save)


def _persist_dir(root: pathlib.Path) -> pathlib.Path | None:
    candidate = root / ".candide"
    if candidate.is_symlink():
        _LOGGER.warning("not persisting: %s is a symlink", candidate)
        return None
    try:
        candidate.mkdir(parents=True, exist_ok=True)
    except OSError:
        _LOGGER.exception("not persisting: cannot create %s", candidate)
        return None
    if candidate.resolve().parent != root.resolve():
        _LOGGER.warning("not persisting: %s resolves outside the workspace", candidate)
        return None
    for name in ("facts.duckdb", "facts.duckdb.wal"):
        if (candidate / name).is_symlink():
            _LOGGER.warning("not persisting: %s is a symlink", candidate / name)
            return None
    _ignore_in_git(candidate)
    _rename_old(candidate)
    return candidate


def _rename_old(folder: pathlib.Path) -> None:
    """The files Candide keeps in a project were .json until 2026-12-28: `prettier --check .` and the like, which know nothing of the .gitignore here,
    took them for the project's own and failed."""
    for old in folder.glob("*.json"):
        kept = old.with_suffix(".kept")
        try:
            if old.is_file() and not old.is_symlink() and not kept.exists():
                when_not_read(lambda: old.rename(kept))
        except OSError:
            _LOGGER.exception("could not rename %s", old)


def _ignore_in_git(folder: pathlib.Path) -> None:
    """Candide's own files never show as changes; one the project wrote stays."""
    try:
        with open(folder / ".gitignore", "x", encoding="utf-8") as file:  # x: never over a link
            file.write("*\n")
    except FileExistsError:
        pass
