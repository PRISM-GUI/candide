"""The Profile tab: where the time of a run went, what fills a program or how deep its stack goes, as a flame graph and as a list of its
functions. The programs are run, and the profiles read, by plugins/profiling.py; this shows the last one."""

from __future__ import annotations

import pathlib
from concurrent.futures import Future

from candide.agents.issue_prompt import profile_task, size_task
from candide.core import profiles, trace_events
from candide.core.build_system import NO_TARGETS
from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range
from candide.core.profiles import Function, Profile
from candide.plugins.diagrams import workspace_key
from candide.ui.debug_window import choose_running
from candide.ui.line_times import LineTimes

PROFILE_KEY = "profile:"  # its tab among the files; no file in the workspace is named so
HOW = (
    "Each box is a function, as wide as the time it took with what it calls, which is under it; or as its bytes, in a program or on the stack. "
    "A click on one goes in and names it above the list: \"Open its code\" there, or a double click on a row, goes to it"
)
BY_FUNCTION, BY_LINE, BY_THREAD = "By function", "By line", "By thread"
COUNTED = (
    "What the processor counted. Instructions a cycle: a recent one does 4 or more at best, and less than 1 most often means that it waits for the memory. "
    "A branch guessed wrong costs about 15 cycles, a cache miss up to some hundreds"
)
_EMPTY = "Run > Profile > Profile File runs the shown Python file and shows here where its time went"
_COLUMNS = ("Function", "Own", "Total", "Share", "Where")
_OF_LINES = ("Line", "Time", "", "Share", "Where")
_OF_THREADS = ("Thread", "Ran", "Waited", "No processor", "Waited mostly for")
_WIDTHS = (0, 100, 100, 100, 320)
_FOR_AGENTS = 20
_WAIT_SECONDS = 20.0
_CODE = ("function", "method", "constructor")


class FunctionRows:
    """What prism.table_field reads."""

    def __init__(self) -> None:
        self.functions: list[Function] = []
        self._cells: list[tuple[str, ...]] = []
        self._columns = _COLUMNS

    def show(self, profile: Profile, root: pathlib.Path) -> None:
        self._columns = _COLUMNS
        self.functions = [row.function for row in profile.rows]
        self._cells = [
            (row.label, one_unit(row.own, profile), one_unit(row.total, profile) + ("+" if row.is_least else ""), f"{row.share:.1%}", profiles.place(row.function, root))
            for row in profile.rows
        ]

    def show_lines(self, profile: Profile, root: pathlib.Path) -> None:
        self._columns = _OF_LINES
        self.functions = [Function(each.text, each.path, each.line) for each in profile.lines]
        self._cells = [
            (line.text, one_unit(line.own, profile), "", f"{line.own / profile.total:.1%}", profiles.place(function, root))
            for line, function in zip(profile.lines, self.functions)
        ]

    def show_threads(self, profile: Profile) -> None:
        self._columns = _OF_THREADS
        self.functions = []  # a thread is no line to open
        longest = max((thread.ran + thread.waited for thread in profile.threads), default=0.0)
        self._cells = [
            (
                f"{thread.name} ({thread.count})" if thread.count > 1 else thread.name,
                _seconds(thread.ran, longest),
                _seconds(thread.waited, longest),
                _seconds(thread.queued, longest),
                thread.mostly,
            )
            for thread in profile.threads
        ]

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._cells)

    def header(self, col: int) -> str:
        return self._columns[col]

    def column_width(self, col: int) -> float:
        return _WIDTHS[col]

    def align_right(self, col: int) -> bool:
        return 1 <= col <= 3

    def cell_text(self, row: int, col: int) -> str:
        return self._cells[row][col] if row < len(self._cells) else ""


def _seconds(value: float, longest: float) -> str:
    return f"{value:.2f} s" if longest >= 10 else f"{value * 1000:.1f} ms"


def one_unit(value: float, profile: Profile) -> str:
    """The same for a whole column, so that it sorts and compares."""
    if profile.unit != "s":
        return f"{value:.0f}"
    return _seconds(value, profile.total)


def _offerable(profile: Profile) -> list[str]:
    """What the choice above the table can list: the lines of the project, or the threads of a compiled program."""
    return [BY_FUNCTION, *([BY_LINE] if profile.lines else []), *([BY_THREAD] if profile.threads else [])]


def title(profile: Profile) -> str:
    whole = ", ".join(filter(None, [f"{profile.title}: {profiles.amount(profile.total, profile.unit)}", profiles.change(profile)]))
    return f"{whole} ({profile.note})" if profile.note else whole


def defined(symbols: list[Symbol], name: list[str]) -> Location | None:
    """Where the function called `name` (its scope first) is, among what a language server found."""
    found = [each for each in symbols if each.name == name[-1] and _scope(each)[-1:] == name[-2:-1]]
    found.sort(key=lambda each: each.kind not in _CODE)
    return found[0].location if found else None


def _scope(symbol: Symbol) -> list[str]:
    return [part for part in symbol.container.split("::") if part and part != "(anonymous namespace)"]


class ProfileSide:
    """Held by the window, `w`: its pf_* fields. UI thread, but where it is said."""

    def __init__(self, window):
        self.w = window
        self._profile: Profile | None = None
        self._chosen = ""  # the label of the function clicked in the graph
        self._profiler = window.core.profiler
        self.lines = LineTimes(window)
        window.pf_can_ask.value = False
        window.pf_title.value = _EMPTY
        window.pf_plot.observe_click(lambda hit: self.choose(getattr(hit, "name", "") or getattr(hit, "label", "")))
        window.pf_when.observe(lambda _clicks: self._plot(by_time=True))
        window.pf_how_long.observe(lambda _clicks: self._plot(by_time=False))
        window.pf_open.observe(lambda _clicks: self.open_label(self._chosen))
        window.pf_rows.observe_activate(self._row_opened)
        window.pf_by.observe(lambda _by: self._list())
        window.pf_ask.observe(lambda _clicks: self.ask())
        if self._profiler is not None:
            window._unsubscribers.append(self._profiler.observe(self._arrived))
            if self._profiler.latest is not None:
                self._draw(self._profiler.latest)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.pf_title),
                        vb.visible_if(w.pf_has_when, lambda: vb.widget(w.pf_when)),
                        vb.visible_if(w.pf_by_time, lambda: vb.widget(w.pf_how_long)),
                        vb.visible_if(w.pf_can_ask, lambda: vb.widget(w.pf_ask)),
                    )
                ),
                vb.visible_if(w.pf_has_counts, lambda: vb.widget(w.pf_counts)),
                vb.visible_if(w.pf_there, lambda: vb.canvas(w.pf_plot)),
                vb.visible_if(w.pf_has_chosen, lambda: vb.hstack(lambda: (vb.widget(w.pf_chosen), vb.widget(w.pf_open)))),
                vb.visible_if(w.pf_has_lines, lambda: vb.hstack(lambda: (vb.widget(w.pf_by), vb.spacer()))),
                vb.visible_if(w.pf_there, lambda: vb.table(w.pf_rows, filter=True, stretch=0)),
            )
        )

    def show(self) -> None:
        self.w._open_tool_tab(PROFILE_KEY)
        if self._profile is not None:
            self.lines.show(self._profile)

    def show_line(self, path: str, line: int) -> None:
        """Of a file, from 0: in the list of lines."""
        self.w._open_tool_tab(PROFILE_KEY)
        self.w.pf_by.value = BY_LINE
        self._list()
        root = self.w.core.workspace.root
        self.w.pf_rows.selection = [at for at, each in enumerate(self._profile.lines) if each.line == line + 1 and pathlib.PurePath(each.path) == root / path]

    # What the user runs

    def profile_file(self) -> None:
        w = self.w
        if w._path is None:
            w.status.value = "Open a file first"
        elif not w._library_files.refuse_library("run"):
            self._run("run.profile_file", path=w._path)

    def profile_test(self, id: str) -> None:
        self._run("run.profile_test", id=id)

    def profile_build_test(self, name: str) -> None:
        self._run("run.profile_build_test", name=name)

    def choose_target(self) -> None:
        if self.w._meson.has_folder(self.choose_target):
            self.w._choose(
                self.w._executables(), lambda name: self._run("run.profile_target", target=name), "Build and profile which program?", NO_TARGETS
            )

    def choose_sizes(self) -> None:
        self._choose_built("What fills which program?", lambda name: self._run("run.sizes", target=name))

    def choose_stack(self) -> None:
        self._choose_built("The stack of which program? Its files are compiled again, aside", lambda name: self._run(self.w._meson.command("stack"), target=name))

    def _choose_built(self, title: str, act) -> None:
        if self.w._meson.has_folder(lambda: self._choose_built(title, act)):
            self.w._choose(self.w._executables(), act, title, NO_TARGETS)

    def choose_program(self) -> None:
        choose_running(self.w, lambda program: self.profile_running(program.pid), "Profile which program? For ten seconds, while it runs")

    def profile_running(self, pid: int) -> None:
        self.w.status.value = "Profiling for ten seconds\u2026"
        self._run("run.profile_running", pid=pid)

    def compile_time(self) -> None:
        w = self.w
        if w._path is None:
            w.status.value = "Open a C or C++ file first"
        elif not w._library_files.refuse_library("compiled"):
            self._run("run.profile_compiling", path=w._path)

    def takes(self, path: str) -> bool:
        """Whether a file of the project is a profile: by its name, or by its first bytes for a .json."""
        if not path.lower().endswith(".json"):
            return path.lower().endswith(profiles.SUFFIXES)
        try:
            with open(self.w.core.workspace.root / path, "rb") as file:
                return trace_events.is_trace(file.read(trace_events.HEAD))
        except OSError:
            return False

    def open_file(self, path: str) -> None:
        self._run("run.open_profile", path=path)

    def run_again(self) -> None:
        self._run("run.again")

    def _run(self, command: str, **arguments) -> None:
        """What the user asked for is shown once it is there; an agent's only changes the tab."""
        before = self._latest()
        self.w._runs.not_in_terminal()
        done = self.w._run_command(command, worker=self.w.core.builder, **arguments)
        done.add_done_callback(lambda _done: self.w._post(lambda: self._show_new(before)))

    def _show_new(self, before: Profile | None) -> None:
        if self._latest() is not before:
            self.show()

    def _latest(self) -> Profile | None:
        return self._profiler.latest if self._profiler is not None else None

    # Showing

    def _arrived(self, profile: Profile, asked: bool) -> None:  # any thread
        self.w._post(lambda: self._draw(profile, asked))

    def _draw(self, profile: Profile, asked: bool = False) -> None:
        w, self._profile = self.w, profile
        w.pf_title.value = title(profile)
        w.pf_there.value = True
        w.pf_has_chosen.value = False
        w.pf_can_ask.value = w.core.agents is not None
        self._plot(by_time=False)
        w.pf_counts.value, w.pf_has_counts.value = profile.counts, bool(profile.counts)
        choices = _offerable(profile)
        if choices != w.pf_by.options:  # a choice says its value again when it gets other options
            w.pf_by.options = choices
        w.pf_has_lines.value = len(choices) > 1
        if w.pf_by.value not in choices:
            w.pf_by.value = BY_FUNCTION
        self._list()
        if asked:
            self.show()
        elif PROFILE_KEY in w.open_files.to_list():
            self.lines.show(profile)

    def _list(self) -> None:
        if self._profile is None:
            return
        source, by = self.w.pf_rows_source, self.w.pf_by.value
        if by == BY_LINE:
            source.show_lines(self._profile, self.w.core.workspace.root)
        elif by == BY_THREAD:
            source.show_threads(self._profile)
        else:
            source.show(self._profile, self.w.core.workspace.root)
        self.w.pf_rows.sort = None
        self.w.pf_rows.refresh()

    def _plot(self, by_time: bool) -> None:
        w, profile = self.w, self._profile
        if profile is None:
            return
        w.pf_by_time.value, w.pf_has_when.value = by_time, bool(profile.timeline) and not by_time
        if by_time:
            w.pf_plot.set_timeline(list(profile.timeline), unit="s")
        else:
            stacks, unit = profiles.drawn(profile)
            w.pf_plot.set_flame_graph(stacks, unit=unit)
        w.pf_plot.reset_view()

    def ask(self) -> None:
        if self._profile is not None and self.w.core.agents is not None:
            said = profiles.hottest(self._profile, self.w.core.workspace.root, _FOR_AGENTS)
            self.w._agents.start_for((size_task if self._profile.unit == "bytes" else profile_task)(self._profile.title, said), "folder", may_continue=True)

    # Going to the code

    def _row_opened(self, row: int) -> None:
        if 0 <= row < len(self.w.pf_rows_source.functions):
            self._open(self.w.pf_rows_source.functions[row])

    def choose(self, label: str) -> None:
        row = next((row for row in self._profile.rows if row.label == label), None) if self._profile is not None else None
        self.w.pf_has_chosen.value = row is not None
        if row is None:
            return
        self._chosen = label
        where = profiles.place(row.function, self.w.core.workspace.root)
        self.w.pf_chosen.value = f"{label}  {where}".strip()
        if self.w.pf_by.value == BY_FUNCTION:  # the row of that function, not of a line nor of a thread
            self.w.pf_rows.selection = [self._profile.rows.index(row)]

    def open_label(self, label: str) -> None:
        function = self._profile.functions.get(label) if self._profile is not None else None
        if function is not None and not function.is_thread:
            self._open(function)

    def _open(self, function: Function) -> None:
        if self._profile.notebook and (number := profiles.cell_number(function)) is not None:
            self.w._notebooks.go_to_number(self._profile.notebook, number, function.line - 1)
        elif not function.path:
            self._look_up(function)
        elif profiles.elsewhere(function, self.w.core.workspace.root):
            self.w.status.value = f"{function.path} is on another computer: not opened"
        elif (self.w.core.workspace.root / function.path).is_file():
            at = Position(function.line - 1, 0)
            path = workspace_key(self.w.core.workspace.root, function.path)
            self.w._going.jump_to(self.w._here(), Location(path, Range(at, at)), "")
        else:
            self.w.status.value = f"{function.path} is not there"

    def _look_up(self, function: Function) -> None:
        """A compiled program says a name only: the language server knows where it is."""
        name = profiles.symbol_name(function)
        if not name or function.name.startswith("["):
            self._unknown(function)
            return
        self.w.status.value = f"Looking for {'::'.join(name)}\u2026"
        future = self.w._runner.submit(self._defined, name)
        future.add_done_callback(lambda done: self.w._post(lambda: self._found(function, done)))

    def _defined(self, name: list[str]) -> Location | None:  # worker thread
        code = self.w.core.code_model
        code.wake(_WAIT_SECONDS)
        return defined(code.workspace_symbols_async(name[-1]).result(_WAIT_SECONDS), name)

    def _found(self, function: Function, done: Future) -> None:
        location = None if done.cancelled() or done.exception() is not None else done.result()
        if location is None:
            self._unknown(function)
        else:
            self.w.status.value = ""
            self.w._going.jump_to(self.w._here(), location, "")

    def _unknown(self, function: Function) -> None:
        self.w.status.value = f"Where {profiles.short_cpp(function.name)} is in the code is not known"
