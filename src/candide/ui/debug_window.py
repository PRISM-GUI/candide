"""Debugging in the window: the Debug panel and its console, the Debug menu, and the paused line,
values and exception in the editors."""

from __future__ import annotations

from collections.abc import Callable

import prism

from candide.core import debug_adapters, processes
from candide.core.build_system import NO_TARGETS
from candide.core.debugger import Frame, ThreadInfo
from candide.core.download import megabytes
from candide.core.thread_waits import Wait
from candide.plugins.build_model import SCRIPT
from candide.plugins.debug import NoDebugger, language_of_running
from candide.plugins.run import language_of_build
from candide.ui import hints, menus, panel_icons
from candide.ui.clipboard import copy_text
from candide.ui.context_menus import selected_text
from candide.ui.console import History
from candide.ui.crashes_window import show_crashes
from candide.ui.debug_panel import open_thread
from candide.ui.debug_values import ValueHover, function_start, inline_notes, name_at, read_locals, with_exception, with_note
from candide.ui.editor_lsp import line_of
from candide.ui.menus import DO_NOT_STOP, SHOW_MEMORY, STOP_ON_CHANGE
from candide.ui.offers import Offer
from candide.ui.tests_panel import TestsSide

# The Debug menu items that ask for one field of the breakpoint on the caret's line.
_BREAKPOINT_ITEMS = {
    "Edit Breakpoint\u2026": "condition",
    "Hit Count\u2026": "hit_condition",
    "Add Log Point\u2026": "log_message",
}
_MOST_COMMAND = 100
# The bar over the code while a program is debugged: the window's button, its name in the menu, and whether it needs a
# paused program.
_STEPS = (
    ("debug_continue", "Continue", True),
    ("debug_pause", "Pause", False),
    ("debug_step_over", "Step Over", True),
    ("debug_step_into", "Step Into", True),
    ("debug_step_out", "Step Out", True),
    ("debug_restart", "Restart", False),
    ("debug_stop", "Stop", False),
)
_BREAKPOINT_PROMPTS = {"condition": "Condition", "hit_condition": "Hit count", "log_message": "Log message"}
CHANGE_VALUE = "Change Value\u2026"
_VALUE_IN_FIELD = 200  # characters of the value a row has now that its prompt starts with


def choose_running(w, act, title: str) -> None:
    """`act(program)` with one of those that run. Reading them takes a moment: not on the window's thread."""

    def read(done) -> None:
        if done.exception() is not None:
            w.status.value = f"No list of programs: {done.exception()}"
            return
        there = {f"{each.text[:_MOST_COMMAND]}  ({each.pid})": each for each in done.result()}
        w._choose(list(there), lambda label: act(there[label]), title, "No program runs")

    asked = w._installer.submit(processes.running, w.core.workspace.root)
    asked.add_done_callback(lambda done: w._post(lambda: read(done)))


def _value_rows(value: str) -> list[tuple[str, str]]:
    return [(line, "normal") for line in value.splitlines() or [""]]


def _value_in_field(value: str) -> str:
    """The value a row has now, when it is short enough to be changed from the field: "" for one of several lines."""
    return value if "\n" not in value and len(value) <= _VALUE_IN_FIELD else ""


class DebugSide:
    """Held by the window, `w`: its debug_*, watch_* and breakpoint_* fields."""

    def __init__(self, window):
        self.w = window
        core, post = window.core, window._post
        self._hint = hints.Hint(hints.DEBUG)
        self.console_log = window._consoles.log_for(
            window.debug_console_lines, window._consoles.run_bases, window.debug_console_menu
        )
        self._history = History()
        self._marked = None  # the call stack tree node the user or the stop selected
        self._breakpoint_at: tuple[str, int, str] | None = None  # what the breakpoint prompt sets
        self._value_at: tuple[str, tuple[int, str], str, tuple] | None = None  # what the value prompt changes: the expression, its row, the value it had, and when
        self._inline_asked = 0  # how many times the values beside the code were asked for: an older answer is not shown over a newer one
        self._paused_path: str | None = None  # the file whose paused line is marked
        self._shown_frame = None  # the frame the editor and the Debug panel show
        self._inline_frame = None  # the frame whose values were asked for, to ask once
        self._values = ValueHover(core.debugger, post)
        self.inline_notes: dict[str, list[tuple[int, str]]] = {}
        self._shown_stop = 0  # the stop whose frames the Debug panel lists
        self._stopped_before = False  # in the program that runs
        self._variables_opened = False  # its first frame's, once
        self._selecting = False
        core.panels.add("debug", "Debug", self.build_panel, area="bottom", icon=panel_icons.DEBUG)
        core.panels.add("debug_console", "Debug Console", self.build_console, area="bottom", icon=panel_icons.DEBUG_CONSOLE)
        core.panels.hold_back("debug_console")  # until a program is debugged
        for field, name, _paused in _STEPS:
            getattr(window, field).observe(lambda _clicks, name=name: self.chosen(name))
        self.set_keys(window._keys)
        window.debug_stack_source.changed = window.debug_stack.refresh
        window.debug_stack_source.on_loaded = self._thread_loaded
        window.debug_vars_source.changed = window.debug_vars.refresh
        window.debug_vars_source.on_scopes = self._scopes_shown
        window.debug_watches_source.changed = window.debug_watches.refresh
        window.debug_exceptions_source.changed = window.debug_exceptions.refresh
        window.debug_stack.observe_selection(self._frame_chosen)
        window.breakpoint_text.on_submit(self._breakpoint_submitted)
        window.value_text.on_submit(self._value_submitted)
        window.debug_console_input.on_submit(self._console_submit)
        window.debug_console_input.on_key(self._console_key)
        window.watch_input.on_submit(self._watch_submit)
        window.watches_menu.on_choice(self._watches_chosen)
        window.watches_menu.on_open(lambda: self._value_menu(self._chosen_watch(), ["Add watch", "Remove watch", "Remove all watches"]))
        window.debug_vars_menu.on_open(lambda: self._value_menu(window.debug_vars_source.expression(window.debug_vars.selected), ["Add watch", "Copy value"]))
        window.debug_vars_menu.on_choice(self._variable_chosen)
        self._unsubscribers = [
            core.debugger.observe(lambda state: post(lambda: self._apply(state))),
            core.exception_filters.observe(lambda: post(self._exception_filters_changed)),
            core.debugger.observe_watches(lambda: post(self._refresh_watches)),
            core.debugger.observe_values(lambda: post(self._values_changed)),
        ]

    def close(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()

    def set_keys(self, keys: dict[str, str]) -> None:
        for field, name, _paused in _STEPS:
            key = keys.get(menus.id_of("debug_menu", name) or menus.id_of("run_menu", name), "")
            self.w.set_tooltip(getattr(self.w, field), f"{name} ({prism.shortcut_text(key)})" if key else name)

    def build_bar(self, vb) -> None:
        # Built when it shows: its tooltips name the keys as they are then.
        vb.visible_if(self.w.debugging, lambda: vb.hstack(lambda: self._build_steps(vb)))

    def _build_steps(self, vb) -> None:
        w = self.w
        for field, _name, paused in _STEPS:
            button = getattr(w, field)
            if field == "debug_continue":  # one place for the two: only one of them makes sense
                vb.visible_if(w.debug_paused, lambda button=button: vb.widget(button))
            elif field == "debug_pause":
                vb.visible_if(w.debug_running, lambda button=button: vb.widget(button))
            elif paused:
                vb.enabled_if(w.debug_paused, lambda button=button: vb.widget(button))
            else:
                vb.widget(button)

    def build_panel(self, vb):
        vb.vstack(lambda: (self._hint.build(vb), vb.hstack(lambda: self._build_columns(vb))))

    def _build_columns(self, vb):
        vb.tree(self.w.debug_stack, detail=False)
        vb.vstack(lambda: (vb.tree(self.w.debug_vars, detail=False), vb.context_menu(self.w.debug_vars_menu)))
        vb.vstack(
            lambda: (
                vb.widget(self.w.watch_input),
                vb.tree(self.w.debug_watches, detail=False),
                vb.context_menu(self.w.watches_menu),
                vb.visible_if(self.w.has_exception_filters, lambda: vb.tree(self.w.debug_exceptions, detail=False)),
            )
        )

    def build_console(self, vb):
        vb.vstack(
            lambda: (
                vb.log_view(self.w.debug_console_lines),
                vb.when_empty(hints.DEBUG_CONSOLE),
                vb.widget(self.w.debug_console_input, enabled=self.w.debug_paused),
                vb.context_menu(self.w.debug_console_menu),
            )
        )

    def build_breakpoint(self, vb):
        vb.vstack(lambda: (vb.widget(self.w.breakpoint_title), vb.widget(self.w.breakpoint_text)))

    def build_value(self, vb):
        vb.vstack(lambda: (vb.widget(self.w.value_title), vb.widget(self.w.value_text)))

    def ask_breakpoint(self, field: str) -> None:
        here = self.w._current_line()
        if here is None:
            self.w.status.value = "Open a file first"
            return
        held = self.w.core.breakpoints.get(*here)
        self._breakpoint_at = (*here, field)
        self.w.breakpoint_title.value = _BREAKPOINT_PROMPTS[field]
        self.w.breakpoint_text.value = getattr(held, field) if held else ""
        self.w.breakpoint_popup.open = True
        self.w.breakpoint_text.focus()

    def _breakpoint_submitted(self, text: str) -> None:
        self.w.breakpoint_popup.open = False
        if self._breakpoint_at is None:
            return
        path, line, field = self._breakpoint_at
        self._breakpoint_at = None
        text = text.strip()
        command, argument = ("debug.add_logpoint", "message") if field == "log_message" else ("debug.edit_breakpoint", field)
        self.w.core.commands.run(command, path=path, line=line, **{argument: text})
        self.w.status.value = f"{_BREAKPOINT_PROMPTS[field]} {'set' if text else 'cleared'} on line {line + 1}"

    def chosen(self, label: str) -> None:
        commands = {
            "Continue": "debug.continue",
            "Step Over": "debug.step_over",
            "Step Into": "debug.step_into",
            "Step Out": "debug.step_out",
            "Step Over One Instruction": "debug.step_over_instruction",
            "Step Into One Instruction": "debug.step_instruction",
            "Pause": "debug.pause",
            "Restart": "debug.restart",
            "Run to Cursor": "debug.run_to_cursor",
            "Stop": "debug.stop",
            "Debug on the Board": "mcu.debug",
        }
        if label in commands:
            self.w._run_command(commands[label], worker=self.w.core.builder)
            if label == "Debug on the Board":
                self._offer_registers()
        elif label == "Debug File":
            self.debug_file()
        elif label == "Debug Target\u2026":
            self.show_targets()
        elif label == "Show Value as Table":
            self.at_caret(self.w._file_pages.open_value)
        elif label == SHOW_MEMORY:
            self.at_caret(self.w._file_pages.open_memory)
        elif label == STOP_ON_CHANGE:
            self.at_caret(lambda expression: self._stop_on_change(expression, expression not in self.w.core.debugger.stopping_on))
        elif label == "Open a Crash\u2026":
            show_crashes(self.w)
        elif label == "Debug Test at Cursor":
            self.w._on_tests(TestsSide.debug_at_caret)
        elif label == "Toggle Breakpoint":
            self.w._toggle_breakpoint()
        elif label in _BREAKPOINT_ITEMS:
            self.ask_breakpoint(_BREAKPOINT_ITEMS[label])
        elif label == "Toggle Breakpoint Enabled":
            self.w.status.value = self.w.core.commands.run("debug.toggle_breakpoint_enabled")

    def _offer_registers(self) -> None:
        """The file that names what Peripherals shows, when a collection has it for this chip and the project does not."""
        found = self.w.core.commands.run("mcu.registers_to_fetch")
        if found is None:
            return
        text = f"See the registers of the {found['chip']} by name while you debug: {found['file']}, {megabytes(found['size'])} from cmsis-svd-data."
        get = lambda: self.w._run_command("mcu.fetch_registers", worker=self.w._installer)
        self.w._offers.make(Offer("registers", text, "Get it", get, "No, thanks", first=True))

    def debug_file(self) -> None:
        if self.w._path is None:
            self.w.status.value = "Open a file first"
            return
        if self.w._library_files.refuse_library("debugged"):
            return
        self.debug_program(self.w._path, None)

    def debug_program(self, path: str, target: str | None) -> None:
        if target is None:
            self.start(self.w.core.languages.for_path(path), "debug.file", {"path": path})
        else:
            self.start(language_of_build(self.w.core), "debug.target", {"target": target})

    def show_targets(self) -> None:
        if not self.w._meson.has_folder(self.show_targets):
            return
        model = self.w._meson.model()
        names = [t.name for t in model.targets if t.type in ("executable", SCRIPT)] if model else []
        self.w._choose(
            names,
            lambda name: self.start(
                language_of_build(self.w.core), "debug.target", {"target": name}
            ),
            "Build and debug which program?",
            NO_TARGETS,
        )

    def show_running(self) -> None:
        choose_running(self.w, self.debug_running, "Debug which program? It goes on running afterwards")

    def debug_running(self, program: processes.Running) -> None:
        self.start(language_of_running(self.w.core, program), "debug.running", {"pid": program.pid})

    def debug_pid(self, pid: int) -> None:
        asked = self.w._installer.submit(processes.find, pid, self.w.core.workspace.root)

        def found(done) -> None:
            if done.exception() is None and done.result() is not None:
                self.debug_running(done.result())
            else:
                self.w.status.value = "That program had ended"

        asked.add_done_callback(lambda done: self.w._post(lambda: found(done)))

    def start(self, language, command: str, args: dict) -> None:
        """Runs a debug command; with no debugger installed for the language, offers to install
        one and tries again."""
        future = self.w._run_command(command, worker=self.w.core.builder, **args)
        future.add_done_callback(
            lambda done: self.w._post(
                lambda: self._debugger_missing(done, language, command, args)
            )
        )

    def debug_kernel(self, title: str, *, waits, again, stop, stop_at, began) -> None:
        """As the plugin's `kernel`; `began` is given what ends the session."""
        w = self.w
        future = w.core.builder.submit(w.core.debug_kernel, title, waits, again, stop, stop_at)
        future.add_done_callback(lambda done: w._post(lambda: self._kernel_asked(done, again, began)))

    def _kernel_asked(self, done, again, began) -> None:
        if done.exception() is not None:
            self.w.status.value = str(done.exception())
        elif isinstance(done.result(), NoDebugger):
            self._offer_install(self.w.core.languages.get("python"), again)
        else:
            began(done.result())

    def _debugger_missing(self, done, language, command: str, args: dict) -> None:
        if (
            language is not None
            and done.exception() is None
            and isinstance(done.result(), NoDebugger)
        ):
            self._offer_install(language, lambda: self.start(language, command, args))

    def _offer_install(self, language, retry) -> None:
        """The pick list of the language's debuggers. Each label asks whether its adapter is
        there (a short Python run), so it is made on the installer's thread."""
        asked = self.w._installer.submit(debug_adapters.choices, language)
        asked.add_done_callback(
            lambda done: self.w._post(lambda: self._offer_made(language, done, retry))
        )

    def _offer_made(self, language, done, retry) -> None:
        if done.exception() is not None:
            self.w.status.value = f"No debugger list: {done.exception()}"
            return
        self._offer_choices(language, dict(done.result()), retry)

    def _offer_choices(self, language, rows: dict[str, str], retry) -> None:
        self.w._choose(
            list(rows),
            lambda label: self._install_debugger(language, rows[label], retry),
            "No debugger is installed for this language: install which one?",
            "Candide knows no debugger for this language",
        )

    def _install_debugger(self, language, name: str, retry) -> None:
        debugger = next(each for each in language.debuggers if each.name == name)
        if not debugger.installable:
            self.w.status.value = f"{name} is a system tool: install it with your package manager"
            return
        future = self.w._run_command(
            "debug.install_adapter", worker=self.w._installer, language=language.name, adapter=name
        )
        future.add_done_callback(
            lambda done: self.w._post(retry) if done.exception() is None else None
        )

    def _exception_filters_changed(self) -> None:
        source = self.w.debug_exceptions_source
        source.update()
        self.w.has_exception_filters.value = source.root_count() > 0
        if source.root_count():
            self.w.debug_exceptions.expand(source.root_at(0))

    def _apply(self, state) -> None:
        same_stop = state.status == "paused" and state.stop == self._shown_stop
        chosen = self._marked if same_stop else None
        opened = [*self._open_threads(), state.thread or 0] if same_stop else [state.thread or 0]
        still_shown = same_stop and self._shown_frame is not None
        self.w._menu_bar.refresh()
        self._hint.show(state.status in ("idle", "ended"))
        if state.status not in ("idle", "ended"):
            self.w.let_in_panel("debug_console")
        self._stopped_before = self._stopped_before and state.status in ("running", "paused")
        self._variables_opened = self._variables_opened and state.status in ("running", "paused")
        stack = self.w.debug_stack_source
        stack.show(state, same_stop)
        self._expand_threads(opened)
        if state.status == "paused" and state.frames:
            self._shown_stop = state.stop
            node = chosen if stack.row(chosen) is not None else stack.top_frame_node(state.thread or 0)
            if still_shown:
                self._mark_frame(node)
                self._sync_inline()
            else:
                self._select_frame(node)
                self._ask_waits(state.stop)
            self._reveal_first_stop()
        else:
            self._clear_paused()
            self.w.debug_vars_source.show(None)
            self.w.debug_watches_source.show(None)
        self.w.debug_paused.value = state.status == "paused"
        self.w.debug_running.value = state.status not in ("idle", "ended", "paused")
        self.w.debugging.value = self.w.debug_bar.value = state.status not in ("idle", "ended")
        self.w.status.value = state.text  # last: opening the file would show its name

    def _ask_waits(self, stop: int) -> None:
        asked = self.w.core.debugger.waits()
        asked.add_done_callback(lambda done: self.w._post(lambda: self._show_waits(stop, () if done.exception() else done.result())))

    def _show_waits(self, stop: int, waits: tuple[Wait, ...]) -> None:
        state = self.w.core.debugger.state
        if waits and state.status == "paused" and state.stop == stop and (deadlock := self.w.debug_stack_source.show_waits(waits)):
            self.w.status.value = deadlock

    def _reveal_first_stop(self) -> None:
        """The panel, at the first stop of a run: after that, whether it shows is the user's choice."""
        if not self._stopped_before and self.w.layout.auto_open in ("", "run", "build"):
            self.w._reveal_panel("debug")
        self._stopped_before = True

    def _open_threads(self) -> list[int]:
        stack = self.w.debug_stack_source
        return [thread for thread in stack.thread_ids() if self.w.debug_stack.is_expanded(stack.thread_node(thread))]

    def _expand_threads(self, threads: list[int]) -> None:
        """Exactly these threads open: the tree keeps a node open while its id exists."""
        stack = self.w.debug_stack_source
        for thread in stack.thread_ids():
            (self.w.debug_stack.expand if thread in threads else self.w.debug_stack.collapse)(stack.thread_node(thread))

    def _mark_frame(self, node: int | None) -> None:
        self._marked = node
        self._selecting = True
        try:
            self.w.debug_stack.selected = node
        finally:
            self._selecting = False

    def _select_frame(self, node: int | None) -> None:
        self._mark_frame(node)
        self._show_row(self.w.debug_stack_source.row(node))

    def _frame_chosen(self, nodes) -> None:
        if not self._selecting and len(nodes) == 1:
            self._marked = nodes[0]
            self._show_row(self.w.debug_stack_source.row(nodes[0]))

    def _show_row(self, row) -> None:
        if isinstance(row, Frame):
            self._show_frame(row)
        elif isinstance(row, ThreadInfo):
            self._thread_picked(row)

    def _thread_picked(self, thread: ThreadInfo) -> None:
        """A thread row picked: steps act on that thread, it opens (so its frames are read when
        not yet), and its top frame is shown once known."""
        if not thread.stopped:
            return
        self.w.core.debugger.thread_id = thread.id
        open_thread(self.w.debug_stack, self.w.debug_stack_source, thread.id)
        self._show_top_frame(thread.id)

    def _thread_loaded(self, thread: int) -> None:
        if self.w.core.debugger.state.status == "paused" and self.w.core.debugger.thread_id == thread:
            self._show_top_frame(thread)

    def _show_top_frame(self, thread: int) -> None:
        node = self.w.debug_stack_source.top_frame_node(thread)
        if node is not None:
            self._show_frame(self.w.debug_stack_source.row(node))

    def _show_frame(self, frame) -> None:
        self._clear_paused()
        self._shown_frame = frame
        self.w.core.debugger.frame_id = frame.id
        self.w.core.debugger.thread_id = frame.thread
        if frame.path and (self.w.core.workspace.root / frame.path).is_file():
            self.w._open(frame.path, focus=False)
            document = self.w._documents.get(frame.path)
            if document is not None:
                document.set_paused_line(frame.line)
                self._paused_path = frame.path
        self._refresh_frame_values(frame)
        self._show_exception()

    def _show_exception(self) -> None:
        if self._paused_path is not None:
            self._set_notes(self._paused_path, self._with_exception([]))

    def _with_exception(self, notes: list[tuple[int, str]]) -> list[tuple[int, str]]:
        """The notes, and the exception (in the error tone) when the frame shown is the one it was
        raised in, in the file shown."""
        state, frame = self.w.core.debugger.state, self._shown_frame
        raised_in = (
            frame is not None
            and state.frames
            and frame.id == state.shown.id
            and frame.path == self._paused_path
        )
        if not raised_in:
            return notes
        return with_exception(notes, frame.line, state.exception) if state.exception else with_note(notes, frame.line, state.changed, "info")

    def _values_changed(self) -> None:
        if self._shown_frame is not None and self.w.core.debugger.state.status == "paused":
            self._refresh_frame_values(self._shown_frame)

    def _refresh_frame_values(self, frame) -> None:
        """What depends on the frame's variables, read again: a console line or the user may have changed them."""
        self._values.clear()
        self._show_inline(frame)
        self.w.debug_vars_source.show(frame.id)
        self.w.debug_watches_source.show(frame.id)
        self.w._file_pages.stopped()

    def _scopes_shown(self, first: int) -> None:
        """The frame's own variables are open at the first stop of a run; after that it is the user's choice."""
        if not self._variables_opened:
            self._variables_opened = True
            self.w.debug_vars.expand(first)

    def is_paused_in(self, path: str | None) -> bool:
        return self._shown_frame is not None and self._shown_frame.path == path

    def _value_menu(self, expression: str, more: list[str]) -> list[str]:
        """What a right click on a row of the variables or of a watch offers: a value can be changed while it is paused."""
        debugger = self.w.core.debugger
        change = [CHANGE_VALUE] if expression and debugger.state.status == "paused" else []
        own = [SHOW_MEMORY, DO_NOT_STOP if expression in debugger.stopping_on else STOP_ON_CHANGE] if expression and debugger.has_memory else []
        return ["Show as Table", *change, *own, "-", *more]

    def _chosen_watch(self) -> str:
        return self.w.debug_watches_source.expression(self.w.debug_watches.selected)

    def _on_value(self, label: str, expression: str, held: tuple[int, str] = (0, ""), present: str = "") -> bool:
        """The lines that both menus have."""
        if label == "Show as Table":
            self.w._file_pages.open_value(expression)
        elif label == SHOW_MEMORY:
            self.w._file_pages.open_memory(expression)
        elif label in (STOP_ON_CHANGE, DO_NOT_STOP):
            self._stop_on_change(expression, label == STOP_ON_CHANGE)
        elif label == CHANGE_VALUE:
            self._ask_value(expression, held, present)
        else:
            return False
        return True

    def _ask_value(self, expression: str, held: tuple[int, str] = (0, ""), present: str = "") -> None:
        """The prompt that asks for another value, with the one the row has now."""
        self._value_at = (expression, held, _value_in_field(present), self._moment())
        self.w.value_title.value = f"New value of {expression}"
        self.w.value_text.value = self._value_at[2]
        self.w.value_popup.open = True
        self.w.value_text.focus()

    def _value_submitted(self, text: str) -> None:
        self.w.value_popup.open = False
        asked, self._value_at = self._value_at, None
        if asked is None:
            return
        expression, (holder, name), present, moment = asked
        if not text.strip() or text == present:
            return
        if moment != self._moment():  # the debugger may have given the row's number to another one since
            self.w.status.value = f"{expression} was not changed: the program went on, or another function is shown"
            return
        done = self.w.core.debugger.set_value(expression, text, holder, name)
        done.add_done_callback(lambda done: self.w._post(lambda: self._value_set(expression, done)))

    def _moment(self) -> tuple:
        """Which stop of the program is shown, and which of its functions."""
        state, frame = self.w.core.debugger.state, self._shown_frame
        return state.status, state.stop, frame.id if frame is not None else None

    def _value_set(self, expression: str, done) -> None:
        if done.cancelled():
            return
        error = done.exception()
        self.w.status.value = f"{expression} is now {done.result()}" if error is None else f"Cannot change {expression}: {str(error) or 'the debugger did not answer'}"

    def _stop_on_change(self, expression: str, on: bool) -> None:
        self.w.core.debugger.add_watch(expression)  # where it shows, and can be taken back
        self.w._run_command("debug.stop_on_change", worker=self.w._installer, expression=expression, on=on)

    def at_caret(self, act: Callable[[str], object]) -> None:
        """On the name at the caret, or on the text selected."""
        document = self.w._documents.get(self.w._path)
        frame = self._shown_frame
        if document is None or frame is None:
            self.w.status.value = "Pause the program first, with the caret on a name"
            return
        line, byte = document.caret
        selected = selected_text(document.text, document.selection).strip()
        expression = selected if selected and "\n" not in selected else name_at(line_of(document.text, line), byte)
        if expression:
            act(expression)
        else:
            self.w.status.value = "Put the caret on a name first"

    def _variable_chosen(self, label: str) -> None:
        source, node = self.w.debug_vars_source, self.w.debug_vars.selected
        expression = source.expression(node)
        if not expression:
            self.w.status.value = "Choose a variable first"
        elif self._on_value(label, expression, source.held(node), source.value(node)):
            return
        elif label == "Add watch":
            self.w.core.debugger.add_watch(expression)
        else:
            copy_text(source.value(node))

    def _clear_paused(self) -> None:
        document = self.w._documents.get(self._paused_path) if self._paused_path else None
        if document is not None:
            document.set_paused_line(None)
            self._set_notes(self._paused_path, [])
        self._paused_path = None
        self._shown_frame = None
        self._inline_frame = None
        self._values.clear()

    def _set_notes(self, path: str, notes: list[tuple[int, str]]) -> None:
        self.w._documents[path].set_line_notes(notes)
        if notes:
            self.inline_notes[path] = notes
        else:
            self.inline_notes.pop(path, None)

    def _show_inline(self, frame) -> None:
        if not self.w.core.debugger.inline_values or self._paused_path != frame.path:
            return
        self._inline_frame = frame
        self._inline_asked = asked = self._inline_asked + 1
        stop = self._shown_stop
        read_locals(self.w.core.debugger, frame.id).add_done_callback(
            lambda done: self.w._post(lambda: self._inline_read(frame, (stop, asked), done))
        )

    def _inline_read(self, frame, asked: tuple[int, int], done) -> None:
        shown = self._shown_frame is frame and (self._shown_stop, self._inline_asked) == asked
        if shown and done.exception() is not None:
            self._inline_frame = None
        if not shown or done.exception() is not None or not self.w.core.debugger.inline_values:
            return
        document = self.w._documents[self._paused_path]
        lines = document.text.split("\n")
        last = min(frame.line, len(lines) - 1)
        first = function_start(lines, frame.name, last, document.language == "python")
        values = done.result()
        self._set_notes(
            self._paused_path,
            self._with_exception(inline_notes(lines, first, last, values, document.language == "python")),
        )

    def _sync_inline(self) -> None:
        """The inline values as the toggle says, for the frame already shown."""
        frame = self._shown_frame
        if frame is None or self._paused_path is None:
            return
        if not self.w.core.debugger.inline_values:
            self._inline_frame = None
            self._set_notes(self._paused_path, self._with_exception([]))
        elif self._inline_frame is not frame:
            self._show_inline(frame)

    def value_hover(self, name: str, document, block: int, byte: int) -> str | None:
        frame = self._shown_frame
        if frame is None or frame.path != name or self.w.core.debugger.state.status != "paused":
            return None
        expression = name_at(line_of(document.text, block), byte)
        if expression is None:
            return None
        return self._values.text(self._shown_stop, frame.id, expression, document.refresh_hover)

    def _console_submit(self, text: str) -> None:
        expression = text.strip()
        if not expression:
            return
        self._history.add(expression)
        self.w.debug_console_input.value = ""
        self.console_log.write([f"> {expression}"], tone="muted")
        if self.w.core.debugger.state.status != "paused":
            self.console_log.write(["Not paused"], tone="warning")
            return
        self.w.core.debugger.evaluate(expression, context="typed").add_done_callback(
            lambda done: self.w._post(lambda: self._console_answered(done))
        )

    def _console_answered(self, done) -> None:
        error = done.exception()
        rows = [(str(error), "error")] if error else _value_rows(done.result().value)
        self.console_log.write_rows(rows)
        if error is None:
            self._values_changed()

    def _console_key(self, key: str) -> bool:
        if key == "Up":
            self.w.debug_console_input.value = self._history.older(
                self.w.debug_console_input.value
            )
        elif key == "Down":
            self.w.debug_console_input.value = self._history.newer()
        else:
            return False
        return True

    def _watch_submit(self, text: str) -> None:
        if text.strip():
            self.w.core.debugger.add_watch(text.strip())
        self.w.watch_input.value = ""

    def _watches_chosen(self, label: str) -> None:
        debugger = self.w.core.debugger
        source, node = self.w.debug_watches_source, self.w.debug_watches.selected
        expression, held, present = self._chosen_watch(), source.held(node), source.value(node)
        if not expression:  # what is being typed in the field, if no watch is chosen
            expression, held, present = self.w.watch_input.value.strip(), (0, ""), ""
        if expression and self._on_value(label, expression, held, present):
            return
        if label == "Add watch":
            self._watch_submit(self.w.watch_input.value)
        elif label == "Remove watch":
            node = self.w.debug_watches.selected
            expression = None if node is None else self.w.debug_watches_source.expression_of(node)
            if expression is not None:
                debugger.remove_watch(expression)
        elif label == "Remove all watches":
            for expression in list(debugger.watches):
                debugger.remove_watch(expression)

    def _refresh_watches(self) -> None:
        frame = self._shown_frame
        self.w.debug_watches_source.show(None if frame is None else frame.id)
