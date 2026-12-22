"""The Candide window: files on the left, editors in the middle, problems below."""

import concurrent.futures
import functools
import json
import logging
import os
import pathlib
import queue
import re
import shutil
import threading

import prism

from candide.core import debug_adapters, navigation, server_choice, tools
from candide.core.code_model import RenameError
from candide.core.core import Core
from candide.core.documents import NotTextError
from candide.core.files import read_json, read_regular, save_text, write_atomic
from candide.core.edits import apply_edits, changed_span
from candide.core.mermaid import block_index_at
from candide.core.location import byte_to_utf16, utf16_to_byte
from candide.core.panels import shown
from candide.core.recent import RecentFiles
from candide.core.syntax_download import DownloadError, default_folder, download
from candide.core.workspace import is_library, names_a_project_file
from candide.ui import breakpoint_marks, menus
from candide.ui.clipboard import copy_text
from candide.ui.console import History, code_lines, output_lines
from candide.ui.console_log import ConsoleLog
from candide.ui.context_menus import editor_items, output_items, selected_text, tab_items
from candide.ui.editor_lsp import (
    EditorLsp,
    byte_position,
    is_outside,
    line_of,
    location_at,
    marks_of,
)
from candide.core.debugger import Frame, ThreadInfo
from candide.ui.debug_panel import (
    CallStackSource,
    ExceptionFiltersSource,
    VariablesSource,
    WatchesSource,
    open_thread,
)
from candide.ui.debug_values import (
    ValueHover,
    function_start,
    inline_notes,
    name_at,
    read_locals,
    with_exception,
)
from candide.ui.diagnostic_hover import diagnostic_rows, hover_text, line_text
from candide.ui.files import FileTree, menu_items
from candide.ui.git_view import FETCH, MORE, PULL, PUSH
from candide.ui.agents_window import NEW_SESSION, MORE as AGENTS_MORE, NO_SESSION, ActionRows, AgentsSide
from candide.ui.disk_changes import changed_texts
from candide.ui.review_window import ALL_REVIEWED, ReviewSide, is_review_key, review_title
from candide.ui.github_window import ISSUES, PULLS, RELEASES, RUNS, GitHubSide, is_github_key, thread_title
from candide.plugins.github_model import VERDICTS
from candide.ui.pull_review_window import is_pull_key, pull_title
from candide.ui.ci_window import is_run_key, run_title
from candide.ui.release_window import is_release_key, release_title
from candide.ui.git_window import ChangeRows, TRUST_QUESTION, GitSide, tab_title
from candide.ui.new_project import NewProjectSide, OTHER_PLACEHOLDER, trust_question
from candide.ui.settings_window import KEYMAPS, KEYS_HINT, THEMES, KeysTable, SettingsSide, apply_theme, keys_of
from candide.ui.tests_panel import NO_TESTS, TestsSide
from candide.ui.tests_view import TestsTree
from candide.ui.trends_panel import TRENDS_KEY, TrendRows, TrendsSide
from candide.ui.wraps_window import REDOWNLOAD_QUESTION, WrapsSide
from candide.plugins.debug import NoDebugger
from candide.plugins.diagrams import diagram_key
from candide.plugins.meson import WRAPS_CHANNEL
from candide.plugins import coverage_model
from candide.plugins.pytest_tests import CHANNEL as TESTS_CHANNEL
from candide.plugins.pytest_tests import FIND_CHANNEL, has_tests
from candide.plugins.run import RUN_CHANNEL
from candide.ui.meson_panel import (
    RUN_ITEM,
    Items,
    OptionsTable,
    folder_summary,
    result_labels,
    target_labels,
    target_menu,
)
from candide.ui.diagram_tab import DiagramTabs, diagram_title, is_diagram_key
from candide.ui.palette import PROMPT, command_query, label, runnable, summary
from candide.ui.problems import ProblemsTree, count_text
from candide.ui.quick_open import moved, rank
from candide.ui.rename import by_file, rename_summary, uniform_ranges, word_at
from candide.ui.search import PREFIX, Hit, find, hit_label, text_query, workspace_texts
from candide.ui.symbol_graph_panel import (
    MoreSource,
    SymbolGraphPanel,
    register_commands,
)
from candide.ui.symbols import (
    FILE_PREFIX,
    WORKSPACE_PREFIX,
    file_query,
    matching,
    symbol_label,
    workspace_query,
)

_LOGGER = logging.getLogger(__name__)
_PLACE = re.compile(r"^(.*):(\d+):(\d+)$")
_MAX_LAYOUT_BYTES = 1_000_000
_MAX_LIBRARY_BYTES = 20_000_000
_START_FILES = 10  # recent files on the Start tab
_LAYOUT_VERSION = 7  # 7: the Agents panel on the right; 6: the Symbol graph panel in the bottom group; 5: the Changes panel on the right
# The panel standing in for the open files while none is open; each file is a panel of its own.
_START = "start"

_EXTENSIONS = {
    ".c": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".toml": "toml",
    ".ini": "toml",
}


_CHOOSE_SERVER = "language.choose_server"
_INSTALL_SERVER = "language.install_server"
_UPDATE_SERVERS = "language.update_servers"
# these two set the status themselves, on the UI thread, when they switch servers
_SETS_OWN_STATUS = (_CHOOSE_SERVER, _INSTALL_SERVER)
# a run's outcome is the status as it is: "stopped", "exited with code 0"
# Posted window commands that run code, build, debug or download: an agent must ask first.
_MUTATING_WINDOW_COMMANDS = frozenset(
    {
        "window.save",
        "window.run_file",
        "window.run_target",
        "window.debug_file",
        "window.debug_target",
        "window.run_test_at_cursor",
        "window.debug_test_at_cursor",
        "window.update_syntax",
        "review.keep",
        "review.drop",
        "review.keep_all",
    }
)
_RUN_COMMANDS = (
    "run.file", "run.target", "run.again", "window.stop", "tests.run", "tests.run_failed", "tests.find", "tests.stop",
)
# a debug command's answer is a problem to show; a start or a step shows through the debug state
_DEBUG_COMMANDS = (
    "debug.file",
    "debug.target",
    "debug.test",
    "debug.continue",
    "debug.step_over",
    "debug.step_into",
    "debug.step_out",
    "debug.pause",
    "debug.restart",
    "debug.run_to_cursor",
)


_RUN_CHANNELS = (RUN_CHANNEL, TESTS_CHANNEL)  # shown in the Run panel
_TEST_ITEMS = {
    "Run All Tests": TestsSide.run,
    "Run Failed Tests": TestsSide.run_failed,
    "Run Test at Cursor": TestsSide.run_at_caret,
}


def status_line(path: str, saved: bool) -> str:
    return f"{path}" + ("" if saved else " (modified)")


def highlight_of(core: Core, path: str) -> str:
    language = core.languages.for_path(path)
    if language is not None and language.highlight:
        return language.highlight
    if prism.has_syntax and (name := prism.syntax_for(pathlib.PurePath(path).name)):
        return name
    return _EXTENSIONS.get(pathlib.Path(path).suffix.lower(), "")


def _tab_title(key: str, library: set[str]) -> str:
    if key == TRENDS_KEY:
        return "Trends"
    if is_diagram_key(key):
        return diagram_title(key)
    if is_review_key(key):
        return review_title(key)
    if is_github_key(key):
        return thread_title(key)
    if is_pull_key(key):
        return pull_title(key)
    if is_run_key(key):
        return run_title(key)
    if is_release_key(key):
        return release_title(key)
    if key not in library:
        return tab_title(key)
    path = pathlib.PurePath(key)
    name = f"{path.parent.name}/{path.name}" if path.name == "__init__.py" else path.name
    return f"{name} (read-only)"


def _has_definitions(folder: pathlib.Path) -> bool:
    return any(folder.glob("*.xml"))


_SIDES = ("left", "right", "top", "bottom")


def _valid_auto_hidden(entries) -> list[dict]:
    """The side-bar panels of a saved layout that make sense; the rest (a hand edit, another
    version) are dropped rather than failing the window."""
    if not isinstance(entries, list):
        return []
    return [
        {
            "name": entry["name"],
            "side": entry["side"],
            "size": float(entry.get("size", 0.0))
            if isinstance(entry.get("size", 0.0), (int, float))
            else 0.0,
            "mates": [m for m in entry.get("mates", []) if isinstance(m, str)]
            if isinstance(entry.get("mates", []), list)
            else [],
            "beside": entry["beside"] if isinstance(entry.get("beside"), str) else "",
        }
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("name"), str)
        and entry.get("side") in _SIDES
    ]


def _valid_names(entries) -> list[str]:
    return (
        [name for name in entries if isinstance(name, str)]
        if isinstance(entries, list)
        else []
    )


def _saved_places(payload: dict) -> dict:
    """The parts of a saved layout beside the docked tree: where each panel not in it went."""
    auto_open = payload.get("auto_open")
    return {
        "auto_hidden": _valid_auto_hidden(payload.get("auto_hidden")),
        "closed": _valid_names(payload.get("closed")),
        "floating": _valid_names(payload.get("floating")),
        "auto_open": auto_open if isinstance(auto_open, str) else "",
        "places": _valid_places(payload.get("places")),
    }


_PLACE_NUMBERS = ("x", "y", "width", "height")


def _valid_places(entries) -> list[dict]:
    """The floating panels' cards of a saved layout that make sense; the rest are dropped."""
    if not isinstance(entries, list):
        return []
    return [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("name"), str)
        and all(_is_number(entry.get(key, 0)) for key in _PLACE_NUMBERS)
    ]


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _panel_names(node) -> list[str]:
    names = list(node.get("panels", []))
    for part in node.get("parts", []):
        names += _panel_names(part)
    return names


def _valid_layout(node) -> bool:
    """The shape of a saved layout; the names in it are the dock's to check."""
    if not isinstance(node, dict):
        return False
    if not isinstance(node.get("panels"), list) or not all(
        isinstance(name, str) for name in node["panels"]
    ):
        return False
    if not isinstance(node.get("active"), int):
        return False
    if not isinstance(node.get("vertical"), bool):
        return False
    if not isinstance(node.get("sizes"), list):
        return False
    parts = node.get("parts")
    return isinstance(parts, list) and all(_valid_layout(part) for part in parts)


class _Window(prism.Model):
    def __init__(self, core: Core, tree_source: FileTree, initial=None):
        super().__init__()
        self.core = core
        self.tree_source = tree_source
        self._path: str | None = None
        self._modified: set[str] = set()
        self._documents: dict[str, object] = {}
        self._open_paths: set[str] = set()
        self.may_reopen = False  # whether whoever runs this window opens it again when `reopening`
        self.reopening = False
        self._library: set[str] = set()  # absolute paths of files outside the workspace, read-only
        self._recent_files = RecentFiles(core.workspace.root, core.persist_dir)
        self._problem_files: set[int] = set()  # the rows already unfolded once
        # What each quick-open row does when chosen: open a file, run a command, go to a match.
        self._quick_actions: list = []
        self._search: concurrent.futures.Future | None = None
        self._searcher = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="candide-search"
        )
        # simplify: one command at a time; a second waits for the first. Cancel or run
        # side by side once a command takes long enough for that to matter.
        # Builds and tests: their own workers, so a second Build runs (and cancels the first,
        # in the plugin) instead of queueing, and other commands never wait behind a build.
        self._builder = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="candide-build"
        )
        self._runner = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="candide-command"
        )
        # Installs take minutes over a slow link: their own worker, one at a time (two pip runs
        # would race on the tools environment), so no other command waits behind them.
        self._installer = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="candide-tools"
        )
        self._installing: set[str] = set()
        self._reloading: str | None = None
        self._closed = False
        self._moving = False
        self._calls: queue.SimpleQueue = queue.SimpleQueue()
        self._logic_thread: int | None = None  # known once a posted call has run on it
        self._lsp = EditorLsp(core.code_model, core.documents, self._post)
        self._jumps = navigation.History()
        core.set_poster(self._post)
        core.on_ui_thread = lambda: threading.get_ident() == self._logic_thread
        self._register_commands()
        core.current_line = self._caret_line
        self._kernel = None
        self._history = History()
        # Its own worker: a slow cell must not hold up the palette's commands.
        self._console_runner = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="candide-console"
        )
        self._unsubscribers = []
        core.panels.add("files", "Files", self._build_files, area="left")
        core.panels.add("problems", "Problems", self._build_problems, area="bottom")
        core.panels.add("console", "Console", self._build_console, area="bottom")
        core.panels.add("build", "Build", self._build_build_panel, area="bottom")
        core.panels.add("run", "Run", self._build_run_panel, area="bottom")
        core.panels.add("debug", "Debug", self._build_debug_panel, area="bottom")
        core.panels.add(
            "debug_console", "Debug Console", self._build_debug_console, area="bottom"
        )
        self._trends = TrendsSide(self)
        self._symbols: SymbolGraphPanel | None = None
        self._setup_symbol_graph()
        self._diagram_tabs: DiagramTabs | None = None
        self._setup_diagram_tabs()
        if "meson.model" in {
            info.name for info in core.commands.list()
        }:  # a Meson project
            core.panels.add("meson", "Meson", self._build_meson_panel, area="right")
        self._tests: TestsSide | None = None
        if core.tests is not None and has_tests(core.workspace.files()):
            self._tests = TestsSide(self, copy_text)
        self._git = GitSide(self, core.workspace.root)
        self._agents = AgentsSide(self)
        self._github: GitHubSide | None = None
        if self._git.git is not None and self._git.github.on_github():  # a trusted folder's
            give = self._agents.start_for if core.agents is not None else None
            self._github = GitHubSide(self, self._git.github, give=give, highlight=lambda path: highlight_of(core, path))
        self._review = ReviewSide(self, lambda path: highlight_of(core, path))
        self._wraps = WrapsSide(self)
        self._new_project = NewProjectSide(self)
        self._settings = SettingsSide(self)
        self._unsubscribers.append(core.settings.observe(self._settings_changed))
        self.core.commands.command("project.new", mutating=True)(self._new_project.command)
        self._build_log = self._console_log_for(self.build_lines, self._build_bases)
        self._wraps_log = self._console_log_for(self.wraps_lines, self._build_bases)
        self._run_cwd: pathlib.Path | None = None
        self._run_log = self._console_log_for(self.run_lines, self._run_bases)
        self._console_log = self._console_log_for(self.console_lines, self._kernel_bases)
        self._debug_console_log = self._console_log_for(self.debug_console_lines, self._run_bases)
        # The Meson target rows as shown, for their right-click menu (row index -> target).
        self._shown_targets: tuple = ()
        # Rows the quick-open popup picks from instead of files (a target, a test, a folder).
        self._choices: list[tuple[str, object]] | None = None
        # The frames of the stop shown, and the file whose paused line is marked.
        self._marked = None  # the call stack tree node the user or the stop selected
        self._breakpoint_at: tuple[str, int, str] | None = None  # what the breakpoint prompt sets
        self._paused_path: str | None = None
        self._shown_frame = None  # the frame the editor and the Debug panel show
        self._inline_frame = None  # the frame whose values were asked for, to ask once
        self._values = ValueHover(core.debugger, self._post)
        self.inline_notes: dict[str, list[tuple[int, str]]] = {}
        self._debug_history = History()
        self._shown_stop = 0  # the stop whose frames the Debug panel lists
        self._selecting = False
        # Each open Markdown file rendered, shown beside its editor.
        self._rendered: dict[str, object] = {}
        # What F2 renames: where the caret was, and the word there.
        self._rename_at = None
        self.layout.value, places = self._initial_layout()
        for part, value in places.items():
            setattr(self.layout, part, value)
        self._unsubscribers.append(core.workspace.observe(self._workspace_changed))
        self._unsubscribers.append(
            core.debugger.observe(
                lambda state: self._post(lambda: self._apply_debug(state))
            )
        )
        self._unsubscribers.append(
            core.breakpoints.observe(
                lambda path, _lines: self._post(lambda: self._show_breakpoints(path))
            )
        )
        self._unsubscribers.append(core.facts.observe(self._facts_changed))
        self._unsubscribers.append(core.observe_status(self._server_status))
        self._unsubscribers.append(core.output.observe(self._output_arrived))
        self._unsubscribers.append(
            core.workspace.observe_build(lambda _folder: self._refresh_meson())
        )
        self.meson_options_source.configure = self._configure_option
        self.debug_stack_source.changed = self.debug_stack.refresh
        self.debug_stack_source.on_loaded = self._thread_loaded
        self.debug_vars_source.changed = self.debug_vars.refresh
        self.debug_watches_source.changed = self.debug_watches.refresh
        self.debug_exceptions_source.changed = self.debug_exceptions.refresh
        self._unsubscribers.append(
            core.exception_filters.observe(lambda: self._post(self._exception_filters_changed))
        )
        self._unsubscribers.append(
            core.debugger.observe_watches(lambda: self._post(self._refresh_watches))
        )
        self.debug_stack.observe_selection(self._frame_chosen)
        self.breakpoint_text.on_submit(self._breakpoint_submitted)
        self.debug_console_input.on_submit(self._debug_console_submit)
        self.debug_console_input.on_key(self._debug_console_key)
        self.watch_input.on_submit(self._watch_submit)
        self.watches_menu.on_choice(self._watches_chosen)
        self.meson_targets.observe_activate(self.meson_targets_source.activate)
        self.meson_tests.observe_activate(self.meson_tests_source.activate)
        self.wraps_rows.observe_activate(self.wraps_rows_source.activate)
        self._refresh_meson()
        self.tree_events.observe(lambda _value: self._apply_workspace_change())
        self.facts_events.observe(self._apply_facts_change)
        self.status_events.observe(self._apply_status)
        self.calls.observe(lambda _value: self._run_posted())
        self.current_file.observe(self._current_changed)
        self.open_files.observe_remove(self._tab_removed)
        self.file_menu.on_choice(self._menu_chosen)
        self.edit_menu.on_choice(self._edit_chosen)
        self.go_menu.on_choice(self._go_chosen)
        self.build_menu.on_choice(self._build_chosen)
        self.run_menu.on_choice(self._run_chosen)
        self.debug_menu.on_choice(self._debug_chosen)
        self.keys_menu.on_choice(lambda name: self._command_action(name)())
        self.review_menu.on_choice(lambda label: self.core.commands.run(_REVIEW_COMMANDS[label]))
        self.meson_targets_menu.on_open(self._targets_menu_items)
        self.meson_targets_menu.on_choice(self._targets_menu_choice)
        for document in (self.build_lines, self.wraps_lines, self.run_lines, self.console_lines, self.debug_console_lines):
            document.set_link_click(self._open_link)
        self._setup_buildtype = _BUILDTYPES[0]
        self.setup_buildtype.observe(self._setup_buildtype_changed)
        self.setup_add_native.observe(
            lambda _clicks: self._add_machine_files(self.setup_native)
        )
        self.setup_add_cross.observe(
            lambda _clicks: self._add_machine_files(self.setup_cross)
        )
        self.setup_template.observe(lambda _clicks: self._new_machine_file())
        self.setup_go.observe(lambda _clicks: self._setup_submit())
        self.setup_cancel.observe(
            lambda _clicks: setattr(self.setup_popup, "open", False)
        )
        self.files.observe_activate(self._activated)
        self.quick_query.observe(lambda _text: self._refresh_quick_open())
        self.quick_query.on_submit(lambda _text: self.accept_quick_open())
        self.console_input.on_submit(self._console_submit)
        self.rename_name.on_submit(self._rename)
        self._name_kind: str | None = None
        self._name_folder: tuple[str, ...] = ()
        self._name_current = ""
        self._delete_path: str | None = None
        self.files_menu.on_open(self._files_menu_items)
        self.files_menu.on_choice(self._files_menu_choice)
        self.editor_menu.on_open(self._editor_menu_items)
        self.editor_menu.on_choice(self._editor_menu_choice)
        self.problems_menu.on_choice(self._problems_menu_choice)
        for menu, document, log in (
            (self.build_output_menu, self.build_lines, self._build_log),
            (self.run_output_menu, self.run_lines, self._run_log),
            (self.console_menu, self.console_lines, self._console_log),
            (self.debug_console_menu, self.debug_console_lines, self._debug_console_log),
        ):
            menu.on_choice(functools.partial(self._output_menu_choice, document, log))
        self.file_name.on_submit(self._file_name_submitted)
        self.delete_yes.observe(lambda _clicks: self._delete_confirmed())
        self.delete_no.observe(
            lambda _clicks: setattr(self.delete_confirm, "open", False)
        )
        self.console_input.on_key(self._console_key)
        self.quick_query.on_key(self._quick_key)
        self.quick_results.observe_selected(self._quick_selected)
        self._refresh_status()
        self._git.start()
        self._agents.start()
        if self._github is not None:
            self._github.refresh()
        self._start_syntax()
        self._settings_changed(core.settings.current)  # PRISM starts dark, with a page's margins
        self.files.expand(self.tree_source.root_at(0))
        self.problems_source.open = self._open_problem
        self.problems.observe_activate(self.problems_source.activate)
        # Kept from the last session, in a folder a cloned project could ship.
        self.problems_source.set_all(
            [fact for fact in core.facts.all("diagnostic") if names_a_project_file(fact.location.path)]
        )
        self._show_problems()
        self.start_files.observe_selected(self._start_file_chosen)
        self._show_recent()
        self._reopen_saved_files()
        if initial is not None:
            self._open(str(initial))

    @property
    def current_path(self) -> str | None:
        return self._path

    @property
    def current_text(self) -> str:
        document = self._documents.get(self._path) if self._path is not None else None
        return document.text if document is not None else ""

    @property
    def current_language(self) -> str:
        document = self._documents.get(self._path) if self._path is not None else None
        return document.language if document is not None else ""

    @property
    def modified(self) -> bool:
        return self._path is not None and self._path in self._modified

    def _build_menu_bar(self, vb) -> None:
        for menu in menus.BAR:
            vb.widget(getattr(self, menu))
        vb.visible_if(self.has_own_keys, lambda: vb.widget(self.keys_menu))

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.menu_bar(lambda: self._build_menu_bar(vb)),
                vb.popup(self.quick_open, self._build_quick_open),
                vb.popup(self.setup_popup, self._build_setup),
                vb.popup(self.rename_popup, self._build_rename),
                vb.popup(self.breakpoint_popup, self._build_breakpoint),
                vb.popup(self.trust_popup, self._git.build_trust),
                vb.popup(self.discard_popup, self._git.build_discard),
                vb.popup(self.file_name_popup, self._build_file_name),
                vb.popup(self.delete_confirm, self._build_delete),
                vb.popup(self.pr_popup, self._git.build_pull_request),
                self._github and vb.popup(self.gh_popup, self._github.build_new),
                self._github and vb.popup(self.pv_popup, self._github.pulls.build_comment),
                self._github and vb.popup(self.pv_send_popup, self._github.pulls.build_send),
                vb.popup(self.wraps_confirm, self._wraps.build_confirm),
                vb.popup(self.ag_popup, self._agents.build_new),
                vb.popup(self.ag_discard_popup, self._agents.build_discard),
                vb.popup(self.np_list_popup, self._new_project.build_list),
                vb.popup(self.np_form_popup, self._new_project.build_form),
                vb.popup(self.np_trust_popup, self._new_project.build_trust),
                vb.popup(self.st_popup, self._settings.build),
                vb.dock(
                    self.layout,
                    self.core.panels.entries(),
                    documents=self.open_files,
                    document=self._build_document,
                    title=lambda key: _tab_title(key, self._library),
                    tooltip=self._tab_tooltip,
                    tab_menu=self._tab_menu,
                    on_tab_menu=self._tab_menu_chosen,
                    start=(_START, "Start", self._build_start),
                    current=self.current_file,
                ),
                vb.status_bar(
                    lambda: (
                        vb.widget(self.status),
                        vb.widget(self.git_branch),
                        vb.widget(self.server),
                        vb.spacer(),
                        vb.widget(self.problem_count),
                        vb.widget(self.caret_place),
                    )
                ),
            )
        )

    def save_current(self) -> None:
        self._save()

    def open_file(self, path: str) -> None:
        """Any thread: opens `path` on the logic thread."""
        self._post(lambda: self._open(path))

    def _post(self, call) -> None:
        self._calls.put(call)
        self.calls.send(0)

    def _run_posted(self) -> None:
        self._logic_thread = threading.get_ident()
        while True:
            try:
                call = self._calls.get_nowait()
            except queue.Empty:
                return
            call()

    def _menu_chosen(self, label: str) -> None:
        if label == "Save":
            self._save()
        elif label == "New Project\u2026":
            self._new_project.show_list()
        elif label == "Go to File\u2026":
            self._show_quick_open()
        elif label == "Command Palette\u2026":
            self._show_quick_open(PROMPT)
        elif label == "Find in Files\u2026":
            self._show_quick_open(PREFIX)
        elif label == "Settings\u2026":
            self._settings.show()

    def _register_commands(self) -> None:
        """The window's actions as commands, for the palette, the kernel and agents.

        A command may run on any thread; these hand themselves to the logic thread."""
        posted = {
            "window.save": (self._save, "Saves the shown file."),
            "window.go_to_file": (self._show_quick_open, "Opens Go to File."),
            "window.settings": (lambda: self._settings.show(), "Opens the settings and the keys."),
            "window.go_to_definition": (
                self._go_to_definition,
                "Goes to the definition of the symbol at the caret.",
            ),
            "window.run_file": (
                self._run_file,
                "Runs the shown file with its language's run command.",
            ),
            "window.trends": (self._show_trends, "Shows the charts of the kept builds, tests and snapshots."),
            "window.run_target": (
                self._show_run_targets,
                "Builds an executable target of the build folder and runs it: picks one.",
            ),
            "window.run_test_at_cursor": (
                lambda: self._on_tests(TestsSide.run_at_caret),
                "Runs the pytest test the caret is in.",
            ),
            "window.debug_test_at_cursor": (
                lambda: self._on_tests(TestsSide.debug_at_caret),
                "Debugs the pytest test the caret is in.",
            ),
            "window.toggle_breakpoint": (
                self._toggle_breakpoint,
                "Toggles a breakpoint on the caret's line.",
            ),
            "window.edit_breakpoint": (
                lambda: self._ask_breakpoint("condition"),
                "Asks for the condition of the breakpoint on the caret's line (empty clears it); makes the breakpoint when there is none.",
            ),
            "window.edit_hit_count": (
                lambda: self._ask_breakpoint("hit_condition"),
                "Asks for the hit count of the breakpoint on the caret's line, such as >= 3 (empty clears it).",
            ),
            "window.add_logpoint": (
                lambda: self._ask_breakpoint("log_message"),
                "Asks for the message a log point on the caret's line prints, with {expression} replaced by its value (empty makes it a plain breakpoint).",
            ),
            "window.debug_file": (
                self._debug_file,
                "Debugs the shown file with its language's debug adapter.",
            ),
            "window.debug_target": (
                self._show_debug_targets,
                "Builds an executable target of the build folder and debugs it: picks one.",
            ),
            "window.update_syntax": (
                self._update_syntax,
                "Downloads the newest KDE syntax definitions and colors with them.",
            ),
            "review.keep": (
                lambda: self._review.keep_at_caret(),
                "Keeps the agent's change at the caret of the shown review tab, or the next one below.",
            ),
            "review.drop": (
                lambda: self._review.drop_at_caret(),
                "Drops the agent's change at the caret of the shown review tab, or the next one below.",
            ),
            "review.next": (
                lambda: self._step_change(True),
                "Moves the caret of the shown review tab to the next change.",
            ),
            "review.previous": (
                lambda: self._step_change(False),
                "Moves the caret of the shown review tab to the previous change.",
            ),
            "review.keep_all": (
                lambda: self._review.keep_all(),
                "Keeps every change of the reviewed agent session that does not conflict with the user's.",
            ),
        }
        for name, (action, doc) in posted.items():
            self.core.commands.command(name, mutating=name in _MUTATING_WINDOW_COMMANDS)(
                self._posting(action, doc)
            )
        self.core.commands.command("window.stop")(self._stop_everything)

    def _posting(self, action, doc: str):
        def run() -> None:
            self._post(action)

        run.__doc__ = doc
        return run

    def _build_quick_open(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.quick_query),
                vb.list(self.quick_results, selectable=True),
            )
        )

    def _show_quick_open(self, query: str = "") -> None:
        self._choices = None
        self.quick_query.value = query
        self._refresh_quick_open()
        self.quick_open.open = True

    @property
    def _recent(self) -> list[str]:
        return self._recent_files.paths()

    def _show_recent(self) -> None:
        paths = self._recent[:_START_FILES]
        self._start_paths = paths
        self.start_files.replace_all([_displayable(path) for path in paths])
        self.start_has_files.value = bool(paths)

    def _start_file_chosen(self, index: int | None) -> None:
        if index is not None and index < len(self._start_paths):
            self._open(self._start_paths[index])

    def _refresh_quick_open(self) -> None:
        query = self.quick_query.value
        if self._choices is not None:
            actions = dict(self._choices)
            labels = rank(list(actions), query)
            self._show_rows(labels, [actions[label] for label in labels])
        elif (search := command_query(query)) is not None:
            self._show_commands(search)
        elif (needle := text_query(query)) is not None:
            self._search_text(query, needle)
        elif (needle := file_query(query)) is not None:
            self._symbols_in_file(query, needle)
        elif (needle := workspace_query(query)) is not None:
            self._symbols_in_project(query, needle)
        else:
            paths = rank(self.core.workspace.files(), query, self._recent)
            self._show_rows(
                paths, [functools.partial(self._open, path) for path in paths]
            )

    def _show_rows(self, labels: list[str], actions: list) -> None:
        self._quick_actions = actions
        self.quick_results.replace_all([_displayable(text) for text in labels])

    def _show_commands(self, search: str) -> None:
        commands = {info.name: info for info in runnable(self.core.commands.list())}
        names = rank(list(commands), search, limit=len(commands))
        self._show_rows(
            [label(commands[name], self._keys.get(name, "")) for name in names],
            [self._command_action(name) for name in names],
        )

    def _command_action(self, name: str):
        if name == _CHOOSE_SERVER:
            return self._choose_server
        if name == _INSTALL_SERVER:
            return self._install_server
        if name == _UPDATE_SERVERS:
            return functools.partial(self._run_command, name, worker=self._installer)
        return functools.partial(self._run_command, name)

    def _file_language(self):
        language = self.core.languages.for_path(self._path) if self._path else None
        if language is None or not language.servers:
            self.status.value = "No language server for this file"
            return None
        return language

    def _choose_server(self) -> None:
        """The pick list of the current file's language servers; the chosen one restarts."""
        language = self._file_language()
        if language is None:
            return
        rows = server_choice.choices(language)
        names = dict(rows)
        self._choose(
            [label for label, _name in rows],
            lambda label: self._pick_server(language.name, names[label]),
        )

    def _pick_server(self, language: str, name: str) -> None:
        """A missing server with an install recipe is installed first, then used."""
        server = server_choice.named(self.core.languages.get(language), name)
        if server.install and not server_choice.installed(server):
            self._install(language, name)
        else:
            self._run_command(_CHOOSE_SERVER, language=language, server=name)

    def _install_server(self) -> None:
        """The current file's language server is installed, then used."""
        language = self._file_language()
        if language is not None:
            self._install(language.name, server_choice.chosen(language).name)

    def _install(self, language: str, server: str) -> None:
        """Installs `server` on its own worker. A second install of the same server while the
        first runs is ignored."""
        if server in self._installing:
            self.status.value = f"Already installing {server}\u2026"
            return
        self._installing.add(server)
        future = self._run_command(
            _INSTALL_SERVER, worker=self._installer, language=language, server=server
        )
        future.add_done_callback(
            lambda _future: self._post(functools.partial(self._installing.discard, server))
        )

    def _search_text(self, query: str, needle: str) -> None:
        self._show_rows([], [])
        if self._search is not None:
            self._search.cancel()  # not started yet: the newer query replaces it
        texts = workspace_texts(
            self.core.workspace.root, self.core.workspace.files(), self._open_text
        )
        self._search = self._searcher.submit(lambda: find(texts, needle))
        self._search.add_done_callback(
            lambda future: self._post(lambda: self._searched(query, future))
        )

    def _symbols_in_file(self, query: str, needle: str) -> None:
        if self._path is None:
            self._show_rows([], [])
            return
        self.core.code_model.document_symbols_async(self._path).add_done_callback(
            lambda future: self._post(
                lambda: self._symbols_found(
                    query, matching(_answer(future) or [], needle)
                )
            )
        )

    def _symbols_in_project(self, query: str, needle: str) -> None:
        if not needle.strip():
            self._show_rows([], [])
            return
        self.core.code_model.workspace_symbols_async(needle.strip()).add_done_callback(
            lambda future: self._post(
                lambda: self._symbols_found(query, _answer(future) or [], place=True)
            )
        )

    def _symbols_found(self, query: str, symbols: list, place: bool = False) -> None:
        if self.quick_query.value != query:
            return  # a newer query asked again
        here = self._caret_location()
        self._show_rows(
            [symbol_label(symbol, place) for symbol in symbols],
            [
                functools.partial(self._jump_to, here, symbol.location, "")
                for symbol in symbols
            ],
        )

    def _open_text(self, path: str) -> str | None:
        document = self.core.documents.get(path)
        return document.text if document is not None else None

    def _searched(self, query: str, future) -> None:
        if future.cancelled() or self.quick_query.value != query:
            return  # a newer query has its own search
        try:
            hits = future.result()
        except Exception as error:
            _LOGGER.exception("find in files failed")
            self.status.value = f"Find in files failed: {error}"
            return
        self._show_rows(
            [hit_label(hit) for hit in hits],
            [functools.partial(self._go_to_hit, hit) for hit in hits],
        )

    def _go_to_hit(self, hit: Hit) -> None:
        self._open(hit.path)
        document = self._documents.get(hit.path)
        if document is not None:
            document.set_caret(hit.line, hit.byte)

    def _quick_selected(self, index) -> None:
        if not self._moving:
            self._open_quick(index)

    def _open_quick(self, index) -> None:
        if index is None or index >= len(self._quick_actions):
            return
        self.quick_open.open = False
        self._quick_actions[index]()

    def _run_command(self, name: str, /, *, worker=None, **args):
        self.status.value = f"{name}\u2026"
        worker = worker or self._runner
        future = worker.submit(self.core.commands.run, name, **args)
        future.add_done_callback(
            lambda future: self._post(lambda: self._command_done(name, future))
        )
        return future

    def _command_done(self, name: str, future) -> None:
        try:
            result = future.result()
        except tools.InstallError as error:  # the message names the server and pip's last line
            self.status.value = str(error)
            return
        except Exception as error:
            _LOGGER.exception("command %s failed", name)
            self.status.value = f"{name} failed: {error}"
            return
        if name in _RUN_COMMANDS:
            self.status.value = summary(result)
        elif name in _DEBUG_COMMANDS:
            if isinstance(result, str):
                self.status.value = result
        elif name not in _SETS_OWN_STATUS:  # a switch sets its own status on the UI thread
            self.status.value = f"{name}: {summary(result)}"

    def _quick_key(self, key: str) -> bool:
        row = moved(self.quick_results.selected, key, len(self._quick_actions))
        if row is not None:
            # The list reports this selection at once; only a click should open a file.
            self._moving = True
            try:
                self.quick_results.selected = row
            finally:
                self._moving = False
        return True

    def accept_quick_open(self) -> None:
        """Opens the selected result, or the best one; Enter in the field calls it."""
        selected = self.quick_results.selected
        self._open_quick(0 if selected is None else selected)

    def _go_chosen(self, label: str) -> None:
        action = {
            "Go to Definition": self._go_to_definition,
            "Go to Declaration": self._go_to_declaration,
            "Find References": self._find_references,
            "Switch Header/Source": self._switch_header_source,
            "Rename Symbol\u2026": self._show_rename,
            "Go to Symbol in File\u2026": functools.partial(
                self._show_quick_open, FILE_PREFIX
            ),
            "Go to Symbol in Project\u2026": functools.partial(
                self._show_quick_open, WORKSPACE_PREFIX
            ),
            "Back": self._go_back,
            "Forward": self._go_forward,
            "Show in symbol graph": self._show_in_symbol_graph,
            "Module map": self._show_module_map_here,
            "Show diagram": self._show_diagram_here,
        }.get(label)
        if action is not None:
            action()

    def _caret_location(self):
        current = self.core.documents.get(self._path) if self._path else None
        if current is None:
            return None
        block, byte = self._documents[current.path].caret
        return location_at(current.path, current.text, block, byte)

    def _toggle_breakpoint(self) -> None:
        if self._path is None:
            self.status.value = "Open a file first"
            return
        here = self._caret_line()
        if here is not None:
            self.core.breakpoints.toggle(*here)

    def _caret_line(self) -> tuple[str, int] | None:
        """Any thread: `_current_line`, read on the logic thread that owns the editors.

        simplify: a closed window never drains the post, so a foreign caller waits out the 30 s;
        and before the first drain the editors are read from the caller's thread."""
        if self._logic_thread in (None, threading.get_ident()):
            return self._current_line()
        answer: concurrent.futures.Future = concurrent.futures.Future()
        self._post(lambda: answer.set_result(self._current_line()))
        return answer.result(timeout=30)

    def _current_line(self) -> tuple[str, int] | None:
        if self._path is None:
            return None
        return self._path, self._documents[self._path].caret[0]

    def _show_breakpoints(self, path: str) -> None:
        document = self._documents.get(path)
        if document is not None:
            breakpoint_marks.show(document, self.core.breakpoints.gutter(path))

    def _go_to_definition(self) -> None:
        self._toggle_from(self._caret_location())

    def _followed(self, path: str, at: tuple[int, int]) -> None:
        """Ctrl+click: the editor moved the caret to `at`; go where F12 would."""
        current = self.core.documents.get(path)
        if current is not None:
            self._toggle_from(location_at(path, current.text, *at))

    def _toggle_from(self, here) -> None:
        """To the definition, or from the definition to the declaration. Both asked at once."""
        if here is None:
            return
        definitions = self.core.code_model.definition_async(here)
        declarations = self.core.code_model.declaration_async(here)
        definitions.add_done_callback(
            lambda _: declarations.add_done_callback(
                lambda _: self._post(
                    lambda: self._jump_to(
                        here,
                        navigation.toggle_target(
                            here,
                            _answer(definitions) or [],
                            _answer(declarations) or [],
                        ),
                        "No definition found",
                    )
                )
            )
        )

    def _go_to_declaration(self) -> None:
        here = self._caret_location()
        if here is None:
            return
        self.core.code_model.declaration_async(here).add_done_callback(
            lambda future: self._post(
                lambda: self._jump_to(
                    here,
                    next(iter(_answer(future) or []), None),
                    "No declaration found",
                )
            )
        )

    def _jump_to(self, here, target, missing: str) -> None:
        if target is None:
            self.status.value = missing
            return
        if is_outside(target.path):
            self.status.value = f"outside the workspace: {target.path}"
            return
        if here is not None:
            self._jumps.jumped(here)
        self._show_location(target)

    def _show_location(self, target) -> None:
        self._open(target.path)
        opened = self.core.documents.get(target.path)
        if opened is not None:
            self._select(opened.path, opened.text, target.range)

    def _select(self, path: str, text: str, span) -> None:
        # From the end back to the start: the name shows selected, the caret sits at its start.
        document = self._documents[path]
        document.set_caret(*byte_position(text, span.end))
        document.set_caret(*byte_position(text, span.start), extend=True)

    def _go_back(self) -> None:
        here = self._caret_location()
        target = self._jumps.back(here) if here is not None else None
        if target is not None:
            self._show_location(target)

    def _go_forward(self) -> None:
        here = self._caret_location()
        target = self._jumps.forward(here) if here is not None else None
        if target is not None:
            self._show_location(target)

    def _find_references(self) -> None:
        here = self._caret_location()
        if here is None:
            return
        self.core.code_model.references_async(here).add_done_callback(
            lambda future: self._post(lambda: self._references_found(here, future))
        )

    def _references_found(self, here, future) -> None:
        places = [
            place for place in _answer(future) or [] if not is_outside(place.path)
        ]
        if not places:
            self.status.value = "No references found"
            return
        hits = [self._hit_at(place) for place in places]
        self._choices = [
            (hit_label(hit), functools.partial(self._jump_to, here, place, ""))
            for hit, place in zip(hits, places)
        ]
        self.quick_query.value = ""
        self._refresh_quick_open()
        self.quick_open.open = True

    def _hit_at(self, place) -> Hit:
        text = self._open_text(place.path)
        if text is None:
            try:
                text = (self.core.workspace.root / place.path).read_text(
                    encoding="utf-8"
                )
            except (OSError, UnicodeDecodeError):
                text = ""
        lines = text.splitlines()
        line = place.range.start.line
        return Hit(place.path, line, 0, lines[line] if line < len(lines) else "")

    def _switch_header_source(self) -> None:
        here = self._caret_location()
        if here is None:
            return
        self.core.code_model.switch_source_header_async(here.path).add_done_callback(
            lambda future: self._post(lambda: self._switched(here, _answer(future)))
        )

    def _switched(self, here, path: str | None) -> None:
        if path is None or is_outside(path):
            self.status.value = "No matching header or source"
            return
        self._jumps.jumped(here)
        self._open(path)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        try:
            self._save_layout()
        except Exception:
            _LOGGER.exception("cannot save the layout")
        finally:
            # A running build stops now rather than keep Candide alive until it ends.
            self._cancel_builds()
            self._stop_run()
            self._builder.shutdown(wait=True, cancel_futures=True)
            # A running command still uses the core: it ends first; queued ones never start.
            self._runner.shutdown(wait=True, cancel_futures=True)
            # not waited for: a pip run can take minutes, and closing must not wait for it
            self._installer.shutdown(wait=False, cancel_futures=True)
            self._searcher.shutdown(wait=True, cancel_futures=True)
            self._close_console()
            self._trends.stop()
            if self._tests is not None:
                self._tests.close()
            self._git.stop()
            if self._github is not None:
                self._github.stop()
            self._agents.stop()
            self._new_project.stop()
            self.core.close()

    def _build_build_panel(self, vb):
        vb.vstack(
            lambda: (
                vb.log_view(self.build_lines),
                vb.context_menu(self.build_output_menu),
            )
        )

    def _build_run_panel(self, vb):
        vb.vstack(
            lambda: (
                vb.log_view(self.run_lines),
                vb.context_menu(self.run_output_menu),
            )
        )

    def _build_debug_panel(self, vb):
        vb.hstack(
            lambda: (
                vb.tree(self.debug_stack, detail=False),
                vb.tree(self.debug_vars, detail=False),
                vb.vstack(
                    lambda: (
                        vb.tree(self.debug_watches, detail=False),
                        vb.widget(self.watch_input),
                        vb.context_menu(self.watches_menu),
                        vb.visible_if(
                            self.has_exception_filters,
                            lambda: vb.tree(self.debug_exceptions, detail=False),
                        ),
                    )
                ),
            )
        )

    def _setup_symbol_graph(self) -> None:
        plugin = self.core.symbol_graph
        if plugin is None:
            return
        self.symbol_more_source.changed = self.symbol_more.refresh
        self._symbols = SymbolGraphPanel(
            self.core,
            plugin,
            self.symbol_diagram,
            caret=self._caret_location,
            open_at=lambda target: self._jump_to(self._caret_location(), target, ""),
            say=lambda message: setattr(self.status, "value", message),
            show_list=self._show_symbol_list,
            more=self.symbol_more_source,
            reveal=self._reveal_symbol_graph,
        )
        self.symbol_more.observe_activate(self._symbols.more_chosen)
        register_commands(self.core, self._symbols)
        self.core.add_teardown(self._symbols.close)
        self.core.panels.add(
            "symbol_graph", "Symbol graph", self._build_symbol_graph, area="bottom"
        )

    def _setup_diagram_tabs(self) -> None:
        plugin = self.core.diagrams
        if plugin is None:
            return
        self._diagram_tabs = DiagramTabs(
            plugin,
            post=self._post,
            open_tab=self._open_tool_tab,
            open_at=lambda target: self._jump_to(self._caret_location(), target, ""),
            new_document=self.new_document,
        )
        self.core.add_teardown(self._diagram_tabs.close)

    def _open_tool_tab(self, key: str) -> None:
        if key in self.open_files.to_list():
            self.current_file.value = key
        else:
            self.open_files.push(key)

    def _step_change(self, forward: bool) -> None:
        if is_pull_key(self.current_file.value):
            self._github.pulls.step(self.current_file.value, forward)
        else:
            self._review.step(forward)

    def _reveal_symbol_graph(self) -> None:
        self._reveal_panel("symbol_graph")

    def _reveal_panel(self, name: str) -> None:
        """Brings panel `name` to the front: reopens it if closed, opens it over the dock if it
        sits on a side bar, else shows its tab."""
        if name in self.layout.closed:
            self.layout.closed = [n for n in self.layout.closed if n != name]
            self._post(lambda: self._raise_panel(name))  # the dock places it on its next pass
        if any(entry["name"] == name for entry in self.layout.auto_hidden):
            self.layout.auto_open = name
            return
        self._raise_panel(name)

    def _show_trends(self) -> None:
        self._open_tool_tab(TRENDS_KEY)

    def _raise_panel(self, name: str) -> None:
        self.layout.value = shown(self.layout.value, name)

    def _show_symbol_list(self, list_shown: bool) -> None:
        self.symbol_list_shown.value = list_shown

    def _show_in_symbol_graph(self) -> None:
        if self._symbols is None:
            self.status.value = "The symbol graph plugin is not loaded"
        else:
            self._symbols.show_symbol()

    def _show_module_map(self, folder: str = "") -> None:
        if self._symbols is None:
            self.status.value = "The symbol graph plugin is not loaded"
        else:
            self._symbols.show_modules(folder)

    def _module_map_folder(self) -> str:
        # The root when there is no file, or the file is outside the workspace.
        path = self.current_path
        if path is None or is_outside(path):
            return ""
        parent = pathlib.PurePosixPath(path).parent
        return "" if parent == pathlib.PurePosixPath(".") else parent.as_posix()

    def _show_diagram_here(self) -> None:
        document = self.core.documents.get(self._path) if self._path else None
        if self.core.diagrams is None or document is None:
            return
        line = self._documents[document.path].caret[0] + 1
        index = block_index_at(document.text, line)
        if index is None:
            self.status.value = "Put the caret in a mermaid block"
            return
        self._show_diagram_file(document.path, index)

    def _show_diagram_file(self, path: str, index: int = 0) -> None:
        plugin = self.core.diagrams
        if plugin is None:
            return
        self._runner.submit(self._show_and_report, plugin, path, index)

    def _show_and_report(self, plugin, path: str, index: int) -> None:
        report = plugin.show_file(path, index)
        if report["status"] == "ok":
            diagram = diagram_key(self.core.workspace.root.resolve(), path, index)
            self._post(lambda: self._diagram_tabs.show(diagram))
        if report["status"] == "error":
            error = report["errors"][0]
            message = f"line {error['line']}: {error['message']}" if error["line"] else error["message"]
            self._post(lambda: setattr(self.status, "value", message))

    def _show_module_map_here(self) -> None:
        self._show_module_map(self._module_map_folder())

    def _build_symbol_graph(self, vb):
        vb.vstack(
            lambda: (
                vb.diagram(self.symbol_diagram),
                vb.visible_if(
                    self.symbol_list_shown,
                    lambda: vb.tree(self.symbol_more, detail=False, filter=True),
                ),
            )
        )

    def _build_debug_console(self, vb):
        vb.vstack(
            lambda: (
                vb.log_view(self.debug_console_lines),
                vb.widget(self.debug_console_input, enabled=self.debug_paused),
                vb.context_menu(self.debug_console_menu),
            )
        )

    def rendered(self, path: str):
        """The rendered Markdown shown beside `path`'s editor."""
        return self._rendered[path]

    def _render(self, path: str) -> None:
        if path in self._rendered:
            self._rendered[path].set_text(self._documents[path].text, markdown=True)

    def _build_meson_panel(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.meson_folder),
                vb.tabs(
                    self.meson_tabs,
                    [
                        (
                            "Options",
                            lambda vb: vb.table(self.meson_options, filter=True),
                        ),
                        (
                            "Targets",
                            lambda vb: vb.vstack(
                                lambda: (
                                    vb.tree(
                                        self.meson_targets, detail=False, filter=True
                                    ),
                                    vb.context_menu(self.meson_targets_menu),
                                )
                            ),
                        ),
                        (
                            "Tests",
                            lambda vb: vb.tree(
                                self.meson_tests, detail=False, filter=True
                            ),
                        ),
                        ("Wraps", self._wraps.build_tab),
                    ],
                ),
            )
        )

    def _refresh_meson(self) -> None:
        names = {info.name for info in self.core.commands.list()}
        model = (
            self.core.commands.run("meson.model") if "meson.model" in names else None
        )
        self.meson_folder.value = folder_summary(model)
        self.meson_options_source.show(model.options if model else ())
        self._shown_targets = model.targets if model else ()
        self.meson_targets_source.show(
            target_labels(model) if model else [],
            [
                functools.partial(
                    self._run_command,
                    "meson.build_target",
                    worker=self._builder,
                    target=t.name,
                )
                for t in (model.targets if model else ())
            ],
        )
        self.meson_tests_source.show(
            result_labels(model) if model else [],
            [
                functools.partial(
                    self._run_command,
                    "meson.test_one",
                    worker=self._builder,
                    name=t.name,
                )
                for t in (model.tests if model else ())
            ],
        )
        for handle in (self.meson_options, self.meson_targets, self.meson_tests):
            handle.refresh()
        self._wraps.refresh()

    def _configure_option(self, name: str, value: str) -> None:
        # Posted: the table is still inside its edit when it calls this.
        self._post(
            lambda: self._run_command(
                "meson.configure", worker=self._builder, name=name, value=value
            )
        )

    def _build_chosen(self, label: str) -> None:
        if label == "Test" and self._tests is not None and "meson.test" not in {info.name for info in self.core.commands.list()}:
            self._tests.run()
        elif label in _BUILD_COMMANDS:
            self._run_command(_BUILD_COMMANDS[label], worker=self._builder)
        elif label == "Cancel":
            self._cancel_builds()
        elif label == "Trends":
            self._show_trends()
        elif label == "Build Target\u2026":
            model = self._meson_model()
            names = [target.name for target in model.targets] if model else []
            self._choose(
                names,
                lambda name: self._run_command(
                    "meson.build_target", worker=self._builder, target=name
                ),
            )
        elif label == "Run Test\u2026":
            model = self._meson_model()
            names = [test.name for test in model.tests] if model else []
            self._choose(
                names,
                lambda name: self._run_command(
                    "meson.test_one", worker=self._builder, name=name
                ),
            )
        elif label == "New Build Folder\u2026":
            self._show_setup()
        elif label == "Build Folder\u2026":
            names = self._meson_call("meson.folders") or []
            self._choose(
                names, lambda name: self._run_command("meson.select", name=name)
            )

    def _run_chosen(self, label: str) -> None:
        if label == "Run File":
            self._run_file()
        elif label == "Run Target\u2026":
            self._show_run_targets()
        elif label == "Run Again":
            self._run_command("run.again", worker=self._builder)
        elif label in _TEST_ITEMS:
            self._on_tests(_TEST_ITEMS[label])
        elif label == "Stop":
            self._run_command("window.stop", worker=self._builder)

    def _on_tests(self, act) -> None:
        if self._tests is None:
            self.status.value = NO_TESTS
        else:
            act(self._tests)

    def _stop_everything(self) -> str:
        """Stop the running program, the running tests, the debugged program and the build of a
        target, whichever is there."""
        names = {info.name for info in self.core.commands.list()}
        answers = [
            self.core.commands.run(name) for name in ("run.stop", "tests.stop", "debug.stop") if name in names
        ]
        return "stopped" if "stopped" in answers else "Nothing is running"

    def _run_file(self) -> None:
        if self._path is None:
            self.status.value = "Open a file first"
            return
        if self._refuse_library("run"):
            return
        self._run_command("run.file", worker=self._builder, path=self._path)

    def _show_run_targets(self) -> None:
        model = self._meson_model()
        names = [t.name for t in model.targets if t.type == "executable"] if model else []
        self._choose(
            names,
            lambda name: self._run_command("run.target", worker=self._builder, target=name),
        )

    def _debug_chosen(self, label: str) -> None:
        commands = {
            "Continue": "debug.continue",
            "Step Over": "debug.step_over",
            "Step Into": "debug.step_into",
            "Step Out": "debug.step_out",
            "Pause": "debug.pause",
            "Restart": "debug.restart",
            "Run to Cursor": "debug.run_to_cursor",
            "Stop": "window.stop",
        }
        if label in commands:
            self._run_command(commands[label], worker=self._builder)
        elif label == "Debug File":
            self._debug_file()
        elif label == "Debug Target\u2026":
            self._show_debug_targets()
        elif label == "Debug Test at Cursor":
            self._on_tests(TestsSide.debug_at_caret)
        elif label == "Toggle Breakpoint":
            self._toggle_breakpoint()
        elif label in _BREAKPOINT_ITEMS:
            self._ask_breakpoint(_BREAKPOINT_ITEMS[label])
        elif label == "Toggle Breakpoint Enabled":
            self.status.value = self.core.commands.run("debug.toggle_breakpoint_enabled")

    def _refuse_library(self, verb: str) -> bool:
        """True, saying so, when the shown tab is a library file."""
        if self._path not in self._library:
            return False
        self.status.value = f"{pathlib.PurePath(self._path).name} is a library file: it is not {verb}"
        return True

    def _debug_file(self) -> None:
        if self._path is None:
            self.status.value = "Open a file first"
            return
        if self._refuse_library("debugged"):
            return
        path = self._path
        self._start_debugging(
            self.core.languages.for_path(path), "debug.file", {"path": path}
        )

    def _show_debug_targets(self) -> None:
        model = self._meson_model()
        names = [t.name for t in model.targets if t.type == "executable"] if model else []
        self._choose(
            names,
            lambda name: self._start_debugging(
                self.core.languages.get("cpp"), "debug.target", {"target": name}
            ),
        )

    def _start_debugging(self, language, command: str, args: dict) -> None:
        """Runs a debug command; with no debugger installed for the language, offers to install
        one and tries again."""
        future = self._run_command(command, worker=self._builder, **args)
        future.add_done_callback(
            lambda done: self._post(
                lambda: self._debugger_missing(done, language, command, args)
            )
        )

    def _debugger_missing(self, done, language, command: str, args: dict) -> None:
        if (
            language is not None
            and done.exception() is None
            and isinstance(done.result(), NoDebugger)
        ):
            self._offer_install(language, lambda: self._start_debugging(language, command, args))

    def _offer_install(self, language, retry) -> None:
        """The pick list of the language's debuggers. Each label asks whether its adapter is
        there (a short Python run), so it is made on the installer's thread."""
        asked = self._installer.submit(debug_adapters.choices, language)
        asked.add_done_callback(
            lambda done: self._post(lambda: self._offer_made(language, done, retry))
        )

    def _offer_made(self, language, done, retry) -> None:
        if done.exception() is not None:
            self.status.value = f"No debugger list: {done.exception()}"
            return
        self._offer_choices(language, dict(done.result()), retry)

    def _offer_choices(self, language, rows: dict[str, str], retry) -> None:
        self._choose(
            list(rows),
            lambda label: self._install_debugger(language, rows[label], retry),
        )

    def _install_debugger(self, language, name: str, retry) -> None:
        debugger = next(each for each in language.debuggers if each.name == name)
        if debugger.install is None:
            self.status.value = f"{name} is a system tool: install it with your package manager"
            return
        future = self._run_command(
            "debug.install_adapter", worker=self._installer, language=language.name, adapter=name
        )
        future.add_done_callback(
            lambda done: self._post(retry) if done.exception() is None else None
        )

    def _exception_filters_changed(self) -> None:
        source = self.debug_exceptions_source
        source.update()
        self.has_exception_filters.value = source.root_count() > 0
        if source.root_count():
            self.debug_exceptions.expand(source.root_at(0))

    def _apply_debug(self, state) -> None:
        same_stop = state.status == "paused" and state.stop == self._shown_stop
        chosen = self._marked if same_stop else None
        opened = [*self._open_threads(), state.thread or 0] if same_stop else [state.thread or 0]
        still_shown = same_stop and self._shown_frame is not None
        stack = self.debug_stack_source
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
        else:
            self._clear_paused()
            self.debug_vars_source.show(None)
            self.debug_watches_source.show(None)
        self.debug_paused.value = state.status == "paused"
        self.status.value = state.text  # last: opening the file would show its name

    def _open_threads(self) -> list[int]:
        stack = self.debug_stack_source
        return [thread for thread in stack.thread_ids() if self.debug_stack.is_expanded(stack.thread_node(thread))]

    def _expand_threads(self, threads: list[int]) -> None:
        """Exactly these threads open: the tree keeps a node open while its id exists."""
        stack = self.debug_stack_source
        for thread in stack.thread_ids():
            (self.debug_stack.expand if thread in threads else self.debug_stack.collapse)(stack.thread_node(thread))

    def _mark_frame(self, node: int | None) -> None:
        self._marked = node
        self._selecting = True
        try:
            self.debug_stack.selected = node
        finally:
            self._selecting = False

    def _select_frame(self, node: int | None) -> None:
        self._mark_frame(node)
        self._show_row(self.debug_stack_source.row(node))

    def _frame_chosen(self, nodes) -> None:
        if not self._selecting and len(nodes) == 1:
            self._marked = nodes[0]
            self._show_row(self.debug_stack_source.row(nodes[0]))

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
        self.core.debugger.thread_id = thread.id
        open_thread(self.debug_stack, self.debug_stack_source, thread.id)
        self._show_top_frame(thread.id)

    def _thread_loaded(self, thread: int) -> None:
        if self.core.debugger.state.status == "paused" and self.core.debugger.thread_id == thread:
            self._show_top_frame(thread)

    def _show_top_frame(self, thread: int) -> None:
        node = self.debug_stack_source.top_frame_node(thread)
        if node is not None:
            self._show_frame(self.debug_stack_source.row(node))

    def _show_frame(self, frame) -> None:
        self._clear_paused()
        self._shown_frame = frame
        self.core.debugger.frame_id = frame.id
        self.core.debugger.thread_id = frame.thread
        if frame.path and (self.core.workspace.root / frame.path).is_file():
            self._open(frame.path)
            document = self._documents.get(frame.path)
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
        state, frame = self.core.debugger.state, self._shown_frame
        raised_in = (
            frame is not None
            and state.frames
            and frame.id == state.frames[0].id
            and frame.path == self._paused_path
        )
        return with_exception(notes, frame.line, state.exception) if raised_in else notes

    def _refresh_frame_values(self, frame) -> None:
        """What depends on the frame's variables, read again: a console line may have changed them."""
        self._values.clear()
        self._show_inline(frame)
        self.debug_vars_source.show(frame.id)
        self.debug_watches_source.show(frame.id)

    def _clear_paused(self) -> None:
        document = self._documents.get(self._paused_path) if self._paused_path else None
        if document is not None:
            document.set_paused_line(None)
            self._set_notes(self._paused_path, [])
        self._paused_path = None
        self._shown_frame = None
        self._inline_frame = None
        self._values.clear()

    def _set_notes(self, path: str, notes: list[tuple[int, str]]) -> None:
        self._documents[path].set_line_notes(notes)
        if notes:
            self.inline_notes[path] = notes
        else:
            self.inline_notes.pop(path, None)

    def _show_inline(self, frame) -> None:
        if not self.core.debugger.inline_values or self._paused_path != frame.path:
            return
        self._inline_frame = frame
        stop = self._shown_stop
        read_locals(self.core.debugger, frame.id).add_done_callback(
            lambda done: self._post(lambda: self._inline_read(frame, stop, done))
        )

    def _inline_read(self, frame, stop: int, done) -> None:
        shown = self._shown_frame is frame and self._shown_stop == stop
        if shown and done.exception() is not None:
            self._inline_frame = None
        if not shown or done.exception() is not None or not self.core.debugger.inline_values:
            return
        document = self._documents[self._paused_path]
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
        if not self.core.debugger.inline_values:
            self._inline_frame = None
            self._set_notes(self._paused_path, self._with_exception([]))
        elif self._inline_frame is not frame:
            self._show_inline(frame)

    def _targets_menu_items(self) -> list[str] | None:
        return target_menu(self._shown_targets, self.meson_targets.selected)

    def _targets_menu_choice(self, label: str) -> None:
        row = self.meson_targets.selected
        if label == RUN_ITEM and row is not None:
            self._run_command(
                "run.target", worker=self._builder, target=self._shown_targets[row].name
            )

    def _edit_chosen(self, label: str) -> None:
        action = {
            "Undo": lambda: self._step_history("undo"),
            "Redo": lambda: self._step_history("redo"),
            "Find": lambda: self._find("open_find"),
            "Replace": lambda: self._find("open_find", replace=True),
            "Find Next": lambda: self._find("find_step", 1),
            "Find Previous": lambda: self._find("find_step", -1),
            "Format Document": self._format_document,
            "Quick Fix\u2026": self._quick_fix,
        }.get(label)
        if action is not None:
            action()

    def _find(self, method: str, *args, **keywords) -> None:
        document = self._documents.get(self._path) if self._path else None
        if document is not None:
            getattr(document, method)(*args, **keywords)

    def _step_history(self, step: str) -> None:
        document = self._documents.get(self._path) if self._path else None
        if document is not None and not getattr(document, step)():
            self.status.value = f"Nothing to {step}"

    def _quick_fix(self) -> None:
        here = self._caret_location()
        if here is None:
            self.status.value = "Open a file first"
            return
        self.core.code_model.code_actions_async(here).add_done_callback(
            lambda future: self._post(lambda: self._fixes_found(future))
        )

    def _fixes_found(self, future) -> None:
        try:
            actions = future.result()
        except Exception as error:
            _LOGGER.exception("quick fixes failed")
            self.status.value = f"Quick fixes failed: {error}"
            return
        if not actions:
            self.status.value = "No quick fix here"
            return
        # simplify: two actions with the same title apply the first; number them if a server does that
        by_title = {}
        for action in actions:
            by_title.setdefault(action.title, action)
        self._choose(list(by_title), lambda title: self._apply_fix(by_title[title]))

    def _apply_fix(self, action) -> None:
        edits = [edit for edit in action.edits if not is_outside(edit.path)]
        for path, group in by_file(edits).items():
            self._apply_edits(path, group)
        self.status.value = action.title

    def _format_document(self) -> None:
        path = self._path
        if path is None or self.core.documents.get(path) is None:
            self.status.value = "Open a file to format"
            return
        asked_on = self._documents[path].text
        # simplify: 4 spaces, as PEP 8; clangd reads .clang-format and ignores these. Per-language
        # editor settings would feed them once Candide has some.
        self.core.code_model.formatting_async(path, 4, True).add_done_callback(
            lambda future: self._post(lambda: self._formatted(path, asked_on, future))
        )

    def _formatted(self, path: str, asked_on: str, future) -> None:
        try:
            edits = future.result()
        except Exception as error:
            _LOGGER.exception("formatting failed")
            self.status.value = f"Format failed: {error}"
            return
        if not edits:
            self.status.value = (
                "Nothing to format, or this language's server does not format"
            )
            return
        if path not in self._documents or self._documents[path].text != asked_on:
            self.status.value = (
                "The file changed while it was formatted: format it again"
            )
            return
        self._apply_edits(path, edits)
        self.status.value = "Formatted"

    def _build_rename(self, vb):
        vb.vstack(lambda: (vb.widget(self.rename_title), vb.widget(self.rename_name)))

    def _show_rename(self) -> None:
        here = self._caret_location()
        if here is None:
            return
        block, byte = self._documents[here.path].caret
        word = word_at(self._open_text(here.path).split("\n")[block], byte)
        if not word:
            self.status.value = "No symbol at the caret to rename"
            return
        self._rename_at = (here, word)
        self.rename_title.value = f"Rename {word} to"
        self.rename_name.value = word
        self.rename_popup.open = True

    def _rename(self, new_name: str) -> None:
        self.rename_popup.open = False
        here, old = self._rename_at
        new_name = new_name.strip()
        if not new_name or new_name == old:
            return
        self.core.code_model.rename_async(here, new_name).add_done_callback(
            lambda future: self._post(lambda: self._renamed(future))
        )

    def _renamed(self, future) -> None:
        try:
            edits = future.result()
        except RenameError as error:
            self.status.value = f"Cannot rename: {error}"
            return
        except Exception as error:
            _LOGGER.exception("rename failed")
            self.status.value = f"Rename failed: {error}"
            return
        edits = [edit for edit in edits if not is_outside(edit.path)]
        if not edits:
            self.status.value = "Nothing to rename"
            return
        for path, group in by_file(edits).items():
            self._apply_edits(path, group)
        self.status.value = rename_summary(edits)

    def _build_breakpoint(self, vb):
        vb.vstack(lambda: (vb.widget(self.breakpoint_title), vb.widget(self.breakpoint_text)))

    def _ask_breakpoint(self, field: str) -> None:
        here = self._current_line()
        if here is None:
            self.status.value = "Open a file first"
            return
        held = self.core.breakpoints.get(*here)
        self._breakpoint_at = (*here, field)
        self.breakpoint_title.value = _BREAKPOINT_PROMPTS[field]
        self.breakpoint_text.value = getattr(held, field) if held else ""
        self.breakpoint_popup.open = True

    def _breakpoint_submitted(self, text: str) -> None:
        self.breakpoint_popup.open = False
        if self._breakpoint_at is None:
            return
        path, line, field = self._breakpoint_at
        self._breakpoint_at = None
        text = text.strip()
        command, argument = ("debug.add_logpoint", "message") if field == "log_message" else ("debug.edit_breakpoint", field)
        self.core.commands.run(command, path=path, line=line, **{argument: text})
        self.status.value = f"{_BREAKPOINT_PROMPTS[field]} {'set' if text else 'cleared'} on line {line + 1}"

    def _build_file_name(self, vb):
        vb.vstack(lambda: (vb.widget(self.file_name_title), vb.widget(self.file_name)))

    def _build_delete(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.delete_text),
                vb.hstack(self.delete_yes, self.delete_no),
            )
        )

    def _files_menu_items(self) -> list[str] | None:
        node = self.files.selected
        if node is None:
            return None
        path = self.tree_source.path_of(node)
        if path is None:
            return ["New file", "New folder", "Show in module map"]
        return menu_items(
            self.tree_source.is_file(node), self.tree_source.letter_of(node)
        )

    def _folder_of(self, node: int) -> tuple[str, ...]:
        parts = self.tree_source.path_of(node).split("/")
        return tuple(parts) if not self.tree_source.is_file(node) else tuple(parts[:-1])

    def _files_menu_choice(self, label: str) -> None:
        node = self.files.selected
        if node is None:
            return
        path = self.tree_source.path_of(node)
        if path is None:
            if label in ("New file", "New folder"):
                self._ask_name(label, ())
            elif label == "Show in module map":
                self._show_module_map()
            return
        if label in ("New file", "New folder", "Rename"):
            current = "" if label != "Rename" else path.split("/")[-1]
            self._ask_name(label, self._folder_of(node), current)
            return
        if label == "Delete":
            self._delete_path = path
            self.delete_text.value = f"Delete {path}? This cannot be undone."
            self.delete_confirm.open = True
        elif label == "Copy path":
            copy_text(str(self.core.workspace.root / path))
        elif label == "Copy relative path":
            copy_text(path)
        elif label == "Show in module map":
            self._show_module_map(path)
        elif label == "Open diff":
            self._git._open_diff(("file", path, False))
        elif label == "Stage":
            self._git._act_named("stage", path)

    def _tab_menu(self, name: str) -> list[str]:
        return tab_items(name, self.open_files.to_list())

    def _tab_menu_chosen(self, name: str, label: str) -> None:
        if label == "Close saved":
            self._close_saved()
        elif label == "Discard edits":
            self._review.discard(name)
        elif label == "Copy path":
            copy_text(str(self.core.workspace.root / name))
        elif label == "Copy relative path":
            copy_text(name)
        elif label == "Show in Files":
            self._git._show_in_files(name)

    def _close_saved(self) -> None:
        names = self.open_files.to_list()
        for index in reversed(range(len(names))):
            if names[index] not in self._modified and not self._review.is_unsaved(names[index]):
                self.open_files.erase(index)

    def _editor_menu_items(self) -> list[str]:
        return editor_items(markdown=self._path is not None and _is_markdown(self._path))

    def _editor_menu_choice(self, label: str) -> None:
        self._go_chosen(label)
        self._edit_chosen(label)
        self._clipboard_chosen(label)

    def _clipboard_chosen(self, label: str) -> None:
        if label == "Paste":
            prism.paste()
        elif label in ("Cut", "Copy"):
            self._copy_selection(cut=label == "Cut")

    def _copy_selection(self, cut: bool) -> None:
        document = self._documents.get(self._path) if self._path else None
        if document is None:
            return
        start, end = document.selection
        if start == end:
            return
        copy_text(selected_text(document.text, (start, end)))
        if cut and self._path not in self._library:
            document.replace(start, end, "")

    def _problems_menu_choice(self, label: str) -> None:
        if label == "Copy":
            node = self.problems.selected
            copy_text(self.problems_source.text_of(node) if node is not None else "")
        elif label == "Copy all":
            copy_text(self.problems_source.text())

    def _output_menu_choice(self, document, log: ConsoleLog, label: str) -> None:
        if label == "Copy":
            copy_text(selected_text(document.text, document.selection))
        elif label == "Copy all":
            copy_text(document.text)
        elif label == "Clear":
            log.clear()

    def _ask_name(self, kind: str, folder: tuple[str, ...], current: str = "") -> None:
        self._name_kind = kind
        self._name_folder = folder
        self._name_current = current
        self.file_name_title.value = kind
        self.file_name.value = current
        self.file_name_popup.open = True

    def _file_name_submitted(self, text: str) -> None:
        name = text.strip()
        self.file_name_popup.open = False
        if not name or name in (".", "..") or "/" in name:
            return
        root = self.core.workspace.root
        target = root.joinpath(*self._name_folder, name)
        if self._name_kind == "Rename" and name == self._name_current:
            return
        if target.exists():
            self.status.value = f"{name} already exists"
            return
        if self._name_kind == "Rename":
            source = root.joinpath(*self._name_folder, self._name_current)
            self._on_disk(lambda: source.rename(target), f"Renamed to {name}", f"Could not rename {self._name_current}")
        else:
            make = target.touch if self._name_kind == "New file" else target.mkdir
            self._on_disk(make, f"Created {name}", f"Could not create {name}")

    def _delete_confirmed(self) -> None:
        self.delete_confirm.open = False
        if self._delete_path is None:
            return
        path = self._delete_path
        self._delete_path = None
        target = self.core.workspace.root / path
        remove = functools.partial(shutil.rmtree, target) if target.is_dir() else target.unlink
        self._on_disk(remove, f"Deleted {path}", f"Could not delete {path}")

    def _on_disk(self, change, done: str, failed: str) -> None:
        """Runs a file or folder change and says in the status bar how it went."""
        try:
            change()
        except OSError as error:
            self.status.value = f"{failed}: {error.strerror or error}"
            return
        self.status.value = done

    def _apply_edits(self, path: str, edits: list) -> None:
        """An open file is edited in place (one undo step); a closed one is rewritten on disk."""
        if self.core.documents.get(path) is None:
            file = self.core.workspace.root / path
            save_text(file, apply_edits(file.read_text(encoding="utf-8"), edits))
            return
        source = self._documents[path]
        uniform = uniform_ranges(source.text, edits)
        if uniform is None:  # the span the edits changed, replaced as one undo step
            span = changed_span(source.text, apply_edits(source.text, edits))
            if span is not None:
                source.replace(*span)
        else:
            new_text, ranges = uniform
            source.replace_each(ranges, new_text)

    def _build_setup(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.setup_title),
                vb.hstack(self.setup_name, self.setup_buildtype),
                vb.hstack(
                    self.setup_native_title, self.setup_add_native, self.setup_template
                ),
                vb.list(self.setup_native),
                vb.hstack(self.setup_cross_title, self.setup_add_cross),
                vb.list(self.setup_cross),
                vb.widget(self.setup_options),
                vb.hstack(self.setup_cancel, self.setup_go),
            )
        )

    def _show_setup(self) -> None:
        self.setup_buildtype.value = _BUILDTYPES[0]
        self.setup_name.value = f"build-{_BUILDTYPES[0]}"
        self.setup_native.replace_all([])
        self.setup_cross.replace_all([])
        self.setup_options.value = ""
        self.setup_popup.open = True

    def _setup_buildtype_changed(self, buildtype) -> None:
        # The name follows the build type until the user names the folder themselves.
        if buildtype and self.setup_name.value == f"build-{self._setup_buildtype}":
            self.setup_name.value = f"build-{buildtype}"
        self._setup_buildtype = buildtype or self._setup_buildtype

    def _add_machine_files(self, files) -> None:
        def chosen(paths, error) -> None:
            if error:
                self.status.value = f"Cannot choose a file: {error}"
            for path in paths:
                files.push(path)

        prism.choose_files(
            chosen, kind="open_many", title="Machine files", filters=_MACHINE_FILES
        )

    def _new_machine_file(self) -> None:
        if "meson.machine_template" not in {
            info.name for info in self.core.commands.list()
        }:
            self.status.value = "Not a Meson project"
            return
        path = self.core.commands.run(
            "meson.machine_template", name=self.setup_name.value
        )
        self.setup_native.push(path)
        self._open(path)

    def _setup_submit(self) -> None:
        self.setup_popup.open = False
        self._run_command(
            "meson.setup",
            worker=self._builder,
            name=self.setup_name.value.strip(),
            buildtype=self.setup_buildtype.value or _BUILDTYPES[0],
            native_files=self.setup_native.to_list(),
            cross_files=self.setup_cross.to_list(),
            options=self.setup_options.value.split(),
        )

    def _cancel_builds(self) -> None:
        if "meson.cancel" in {info.name for info in self.core.commands.list()}:
            self.core.commands.run("meson.cancel")

    def _stop_run(self) -> None:
        """The running program ends now: the shutdown below waits for the task running it."""
        self._stop_everything()

    def _meson_call(self, name: str):
        """A Meson query, or None when the project has no Meson plugin active."""
        if name not in {info.name for info in self.core.commands.list()}:
            self.status.value = "Not a Meson project"
            return None
        return self.core.commands.run(name)

    def _meson_model(self):
        return self._meson_call("meson.model")

    def _choose(self, labels: list[str], act) -> None:
        """The quick-open popup, picking among `labels`; the chosen one goes to `act`."""
        self._choices = [(label, functools.partial(act, label)) for label in labels]
        self.quick_query.value = ""
        self._refresh_quick_open()
        self.quick_open.open = True

    def reopen(self) -> bool:
        """Closes the window to open the folder again: agents, plugins and GitHub start with the
        folder. False, and nothing happens, when that would lose edits or end a program."""
        debugging = self.core.debugger.state.status not in ("idle", "ended")
        busy = self._modified or self.core.output.running or debugging or self._kernel is not None
        if busy or not self.may_reopen:
            return False
        self.reopening = True
        prism.quit()
        return True

    def _output_arrived(self, event) -> None:
        if event.channel == FIND_CHANNEL:
            return
        if event.channel in _RUN_CHANNELS and event.kind == "start":
            self._run_cwd = event.cwd
        self._log_of_channel(event.channel).apply(event)
        if event.kind != "lines" and event.channel != WRAPS_CHANNEL:
            self._post(lambda: self._reveal_output(event))

    def _log_of_channel(self, channel: str) -> ConsoleLog:
        return {RUN_CHANNEL: self._run_log, TESTS_CHANNEL: self._run_log, WRAPS_CHANNEL: self._wraps_log}.get(channel, self._build_log)

    def _reveal_output(self, event) -> None:
        if event.kind == "start":
            self._reveal_panel("run" if event.channel in _RUN_CHANNELS else "build")
        elif event.kind == "finish" and event.channel not in _RUN_CHANNELS:
            self._refresh_meson()  # a compile may have reconfigured; a test run has results

    def _console_log_for(self, document, bases) -> ConsoleLog:
        return ConsoleLog(document, bases, self.core.workspace.root)

    def _build_bases(self) -> list[pathlib.Path]:
        folder = self.core.workspace.active_build
        root = self.core.workspace.root
        return [root] if folder is None else [folder.path, root]

    def _run_bases(self) -> list[pathlib.Path]:
        root = self.core.workspace.root
        return [root] if self._run_cwd is None else [self._run_cwd, root]

    def _kernel_bases(self) -> list[pathlib.Path]:
        return [pathlib.Path(os.getcwd()), self.core.workspace.root]

    def _open_link(self, target: str) -> None:
        place = _PLACE.match(target)
        if place is None:
            self.status.value = f"cannot open {target}"
            return
        path, line, column = place.groups()
        if pathlib.PurePosixPath(path).is_absolute():
            # simplify: not opened; open such files read-only when the editor has a read-only mode.
            self.status.value = f"{path} is outside the workspace"
            return
        self._open(path)
        document = self._documents.get(path)
        if document is not None:
            text = self.core.documents.get(path).text
            document.set_caret(int(line), utf16_to_byte(line_of(text, int(line)), int(column)))

    def _close_console(self) -> None:
        if self._kernel is not None:
            self._kernel.interrupt()  # a cell still running stops before the kernel does
        self._console_runner.shutdown(wait=True, cancel_futures=True)
        if self._kernel is not None:
            self._kernel.stop()

    def _build_files(self, vb):
        vb.vstack(
            lambda: (
                vb.tree(self.files, detail=False, filter=True),
                vb.context_menu(self.files_menu),
            )
        )

    def _build_document(self, vb, path: str) -> None:
        if path == TRENDS_KEY:
            self._trends.build(vb)
            return
        if is_diagram_key(path):
            self._diagram_tabs.build(vb, path)
            return
        if path in self._git.diffs:
            vb.text_view(self._git.diffs[path])
            return
        if path in self._review.documents:
            self._review.build_tab(vb, path)
            return
        if is_github_key(path):
            self._github.build_tab(vb, path)
            return
        if is_pull_key(path):
            self._github.pulls.build_tab(vb, path)
            return
        if is_run_key(path):
            self._github.ci.build_tab(vb, path)
            return
        if is_release_key(path):
            self._github.releases.build_tab(vb, path)
            return
        document = self._documents.get(path)
        if path in self._library:
            vb.vstack(
                lambda: (
                    vb.code_editor(document, read_only=True),
                    vb.context_menu(self.editor_menu),
                )
            )
        elif path in self._rendered:
            rendered = self._rendered[path]
            vb.vstack(
                lambda: (
                    vb.code_editor(
                        document,
                        preview=lambda vb: vb.text_view(rendered, follow_editor=True),
                    ),
                    vb.context_menu(self.editor_menu),
                )
            )
        elif document is not None:
            vb.vstack(
                lambda: (vb.code_editor(document), vb.context_menu(self.editor_menu))
            )

    def _build_start(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.widget(self.start_hint),
                vb.hstack(lambda: (vb.widget(self.np_start_button), vb.spacer())),
                vb.visible_if(
                    self.start_has_files,
                    lambda: vb.vstack(
                        lambda: (vb.widget(self.start_files_title), vb.list(self.start_files, selectable=True))
                    ),
                ),
            )
        )

    def _build_problems(self, vb):
        vb.vstack(
            lambda: (
                vb.tree(self.problems, detail=False, filter=True),
                vb.context_menu(self.problems_menu),
            )
        )

    def _build_console(self, vb):
        vb.vstack(
            lambda: (
                vb.log_view(self.console_lines),
                vb.widget(self.console_input),
                vb.context_menu(self.console_menu),
            )
        )

    def _console_submit(self, code: str) -> None:
        if not code.strip():
            return
        self._history.add(code)
        self.console_input.value = ""
        self._console_log.reset_colour()
        self._console_log.write_rows(code_lines(code))
        self._console_runner.submit(self._console_execute, code).add_done_callback(
            lambda future: self._post(lambda: self._console_done(future))
        )

    def _console_execute(self, code: str):
        if self._kernel is None:
            from candide.kernel import Kernel  # IPython: loaded on the first line run

            self._kernel = Kernel(self.core)
            self._kernel.start()
        return self._kernel.execute(code)

    def _console_done(self, future) -> None:
        try:
            self._console_log.write_rows(output_lines(future.result()))
        except Exception as error:
            _LOGGER.exception("the console failed")
            self._console_log.write([f"console error: {error}"], tone="error")

    def _debug_console_submit(self, text: str) -> None:
        expression = text.strip()
        if not expression:
            return
        self._debug_history.add(expression)
        self.debug_console_input.value = ""
        self._debug_console_log.write([f"> {expression}"], tone="muted")
        if self.core.debugger.state.status != "paused":
            self._debug_console_log.write(["Not paused"], tone="warning")
            return
        self.core.debugger.evaluate(expression, context="repl").add_done_callback(
            lambda done: self._post(lambda: self._debug_console_answered(done))
        )

    def _debug_console_answered(self, done) -> None:
        error = done.exception()
        rows = [(str(error), "error")] if error else _value_rows(done.result().value)
        self._debug_console_log.write_rows(rows)
        if error is None and self._shown_frame is not None:
            self._refresh_frame_values(self._shown_frame)

    def _debug_console_key(self, key: str) -> bool:
        if key == "Up":
            self.debug_console_input.value = self._debug_history.older(
                self.debug_console_input.value
            )
        elif key == "Down":
            self.debug_console_input.value = self._debug_history.newer()
        else:
            return False
        return True

    def _watch_submit(self, text: str) -> None:
        if text.strip():
            self.core.debugger.add_watch(text.strip())
        self.watch_input.value = ""

    def _watches_chosen(self, label: str) -> None:
        debugger = self.core.debugger
        if label == "Add watch":
            self._watch_submit(self.watch_input.value)
        elif label == "Remove watch":
            node = self.debug_watches.selected
            expression = None if node is None else self.debug_watches_source.expression_of(node)
            if expression is not None:
                debugger.remove_watch(expression)
        elif label == "Remove all watches":
            for expression in list(debugger.watches):
                debugger.remove_watch(expression)

    def _refresh_watches(self) -> None:
        frame = self._shown_frame
        self.debug_watches_source.show(None if frame is None else frame.id)

    def _console_key(self, key: str) -> bool:
        if key == "Up":
            self.console_input.value = self._history.older(self.console_input.value)
        elif key == "Down":
            self.console_input.value = self._history.newer()
        else:
            return False
        return True

    def _initial_layout(self) -> tuple[dict, dict]:
        """The saved arrangement and where the other panels went, else the default with none."""
        persist_dir = self.core.persist_dir
        if persist_dir is not None:
            path = persist_dir / "layout.json"
            if path.is_file():
                payload = read_json(path, _MAX_LAYOUT_BYTES, allow_symlink=False)
                # A name the app no longer has (a deleted file, a plugin's panel) just leaves
                # the layout: the dock drops it, and adds the panels the layout lacks.
                if (
                    isinstance(payload, dict)
                    and payload.get("version") == _LAYOUT_VERSION
                    and _valid_layout(payload.get("layout"))
                ):
                    return payload["layout"], _saved_places(payload)
        return self.core.panels.default_layout(documents=_START), _saved_places({})

    def _reopen_saved_files(self) -> None:
        """The files the saved layout shows, open again so that it comes back as it was."""
        files = set(self.core.workspace.files())
        for path in _panel_names(self.layout.value):
            if path in files:
                self._open(path, recent=False)

    def _save_layout(self) -> None:
        persist_dir = self.core.persist_dir
        if persist_dir is None:
            return
        path = persist_dir / "layout.json"
        write_atomic(
            path,
            json.dumps(
                {
                    "version": _LAYOUT_VERSION,
                    "layout": self.layout.value,
                    "auto_hidden": self.layout.auto_hidden,
                    "closed": self.layout.closed,
                    "floating": self.layout.floating,
                    "auto_open": self.layout.auto_open,
                    "places": self.layout.places,
                },
            ),
        )

    def _tab_title(self, key: str) -> str:
        return _tab_title(key, self._library)

    def _tab_tooltip(self, key: str) -> str:
        if key == TRENDS_KEY or any(
            is_one(key) for is_one in (is_diagram_key, is_review_key, is_github_key, is_pull_key, is_run_key, is_release_key)
        ):
            return key
        return str(self.core.workspace.root / key)

    def _is_library(self, path: str) -> bool:
        return is_library(self.core.workspace.root, path)

    def _open_library(self, path: str) -> None:
        """A file outside the workspace (a debugged frame's library): a read-only tab, kept
        out of the documents the project and its language servers share."""
        try:
            text = read_regular(
                self.core.workspace.root / path, _MAX_LIBRARY_BYTES, allow_symlink=True
            ).decode("utf-8").replace("\r\n", "\n")
        except (OSError, ValueError) as error:
            self.status.value = f"{path} cannot be shown: {error}"
            return
        if path not in self._documents:
            self._library.add(path)
            self._new_document(path, text, library=True)
        if path in self.open_files.to_list():
            self.current_file.value = path
        else:
            self.open_files.push(path)
        self._path = path
        self._refresh_status()
        self._refresh_problems()

    def _open(self, path: str, *, recent: bool = True) -> None:
        if self._is_library(path):
            self._open_library(path)
            return
        was_open = self.core.documents.get(path) is not None
        try:
            document = self.core.documents.open(path)
        except FileNotFoundError:
            self.status.value = f"{path} is gone"
            return
        except NotTextError:
            self.status.value = f"{path} is not a text file"
            return
        key = document.path
        source = self._documents.get(key)
        if source is None:
            source = self._new_document(key, document.text)
        elif (
            not was_open and key not in self._modified and source.text != document.text
        ):
            self._reload(key, document.text)
        if key in self.open_files.to_list():
            self.current_file.value = key  # its panel comes to the front
        else:
            self.open_files.push(key)  # the dock gives it a panel and makes it current
        self._open_paths.add(key)
        if key.lower().endswith(".mmd"):
            self._show_diagram_file(key)
        if recent:
            self._recent_files.add(key)
            self._show_recent()
        self._path = key
        self._refresh_status()
        self._refresh_problems()

    def _new_document(self, path: str, text: str, library: bool = False):
        source = self.new_document(text)
        source.set_language(highlight_of(self.core, path))
        breakpoint_marks.attach(source, path, self.core.breakpoints)
        self._documents[path] = source
        source.observe_caret(lambda _at, name=path: self._show_caret(name))
        if not library:
            self._wire_project_document(source, path)
        return source

    def _wire_project_document(self, source, path: str) -> None:
        source.observe(lambda *_, name=path: self._edited(name))
        source.set_hover(
            lambda block, byte, name=path: self._hover(name, block, byte),
            markdown=True,
        )
        source.set_gutter_hover(
            lambda block, name=path: self._gutter_hover(name, block), markdown=True
        )
        source.observe_follow(
            lambda at, name=path: self._post(lambda: self._followed(name, at))
        )
        source.set_completer(
            lambda block, byte, name=path: self._lsp.completions(
                name, self._documents[name], block, byte
            )
        )
        if prism.has_markdown and _is_markdown(path):
            self._rendered[path] = self.new_document("")
            self._render(path)
        self._refresh_marks(path)
        self._git.opened(path)

    def _hover(self, name: str, block: int, byte: int) -> str | None:
        document = self._documents[name]
        column = byte_to_utf16(line_of(document.text, block), byte)
        warnings = diagnostic_rows(self.core.facts.of(name, "diagnostic"))
        server = self._lsp.hover(name, document, block, byte)
        text = hover_text(warnings, block, column, server)
        value = self._value_hover(name, document, block, byte)
        return text if value is None else "\n\n---\n\n".join(filter(None, (value, text)))

    def _value_hover(self, name: str, document, block: int, byte: int) -> str | None:
        frame = self._shown_frame
        if frame is None or frame.path != name or self.core.debugger.state.status != "paused":
            return None
        expression = name_at(line_of(document.text, block), byte)
        if expression is None:
            return None
        return self._values.text(self._shown_stop, frame.id, expression, document.refresh_hover)

    def _gutter_hover(self, name: str, block: int) -> str | None:
        warnings = diagnostic_rows(self.core.facts.of(name, "diagnostic"))
        held = self.core.breakpoints.get(name, block)
        parts = filter(None, (held.describe() if held else "", line_text(warnings, block)))
        return "\n\n".join(parts) or None

    def _reload(self, path: str, text: str) -> None:
        self._reloading = path
        try:
            self._documents[path].set_text(text)
        finally:
            self._reloading = None

    def _activated(self, node) -> None:
        path = self.tree_source.path_of(node)
        if path is not None and self.tree_source.is_file(node):
            self._open(path)

    def _current_changed(self, path: str) -> None:
        self._path = path if path in self._documents else None  # a diff tab is no file
        self._refresh_status()
        self._refresh_problems()
        self._show_caret(self._path)
        self._reveal_file(self._path)
        if is_diagram_key(path) and self._diagram_tabs is not None:
            self._diagram_tabs.focused(path)

    def _reveal_file(self, path: str | None) -> None:
        """The tree shows the file being edited."""
        node = self.tree_source.id_of(path) if path is not None and path not in self._library else None
        if node is not None and node != self.files.selected:
            self.files.reveal(node)

    def _tab_removed(self, _index: int) -> None:
        names = set(self.open_files.to_list())
        diffs = self._git.diffs
        for key in [key for key in diffs if key not in names]:
            del diffs[key]
        names -= diffs.keys()
        names = self._review.tabs_closed(names)
        if self._github is not None:
            names = self._github.tabs_closed(names)
        names = self._without_diagram_tabs(names) - {TRENDS_KEY}
        for key in self._library - names:
            self._library.discard(key)
            del self._documents[key]
        gone = self._open_paths - names
        self._open_paths = names
        for path in gone & self._documents.keys():
            self._documents[path].close_find()
        kept = gone & self._modified
        for path in gone - kept:
            self.core.documents.close(path)
        for path in kept:
            # Posted: the dock picks the next current file after this, which redraws the status.
            self._post(
                lambda path=path: setattr(
                    self.status, "value", f"{path} has unsaved edits; buffer kept"
                )
            )

    def _without_diagram_tabs(self, names: set[str]) -> set[str]:
        """Forgets the diagrams of the tabs just closed; what is left are the file tabs."""
        if self._diagram_tabs is not None:
            for key in self._diagram_tabs.keys() - names:
                self._diagram_tabs.closed(key)
        return {key for key in names if not is_diagram_key(key)}

    def _edited(self, path: str) -> None:
        self._lsp.forget()
        self._git.edited(path)
        # simplify: rendered on each change; cmark parses a README in well under a
        # millisecond. Debounce if a long document makes typing lag.
        self._render(path)
        if path == self._reloading:
            return
        document = self._documents[path]
        self.core.documents.change(path, document.text)
        self._modified.add(path)
        if path == self._path:
            self._refresh_status()

    def _save(self) -> None:
        if self._review.save(self.current_file.value):
            return
        if self._path is None or self._path in self._library:
            return
        self._write(self._path)
        if self.core.settings.current.format_on_save:
            self._format_saved(self._path)

    def _write(self, path: str) -> None:
        save_text(self.core.workspace.root / path, self._documents[path].text)
        self._modified.discard(path)
        self._refresh_status()

    def _format_saved(self, path: str) -> None:
        """The file is saved first: a slow or absent formatter never holds a save back."""
        asked_on = self._documents[path].text
        self.core.code_model.formatting_async(path, 4, True).add_done_callback(
            lambda future: self._post(lambda: self._saved_formatted(path, asked_on, future))
        )

    def _saved_formatted(self, path: str, asked_on: str, future) -> None:
        edits = _answer(future)
        if edits and path in self._documents and self._documents[path].text == asked_on:
            self._apply_edits(path, edits)
            self._write(path)

    def _settings_changed(self, settings) -> None:
        self._post(functools.partial(self._apply_settings, settings))

    def _apply_settings(self, settings) -> None:
        apply_theme(settings)
        keys, _problems = keys_of(settings)
        if keys != self._keys:
            self._keys = keys
            for menu, items in menus.BAR.items():
                getattr(self, menu).items = menus.prism_items(items, keys)
            self.keys_menu.items = menus.command_items(keys)
            self.has_own_keys.value = bool(self.keys_menu.items)

    def _workspace_changed(self, paths) -> None:
        self.tree_events.send(1)
        self._post(lambda: self._reload_changed(paths))

    def _reload_changed(self, paths) -> None:
        """An open file changed on disk (an agent's edit) shows its new text, unless it has
        edits of its own."""
        shown = {path: document.text for path, document in self._documents.items()}
        keep = self._modified | self._library
        for path, text in changed_texts(self.core.workspace.root, paths, shown, keep).items():
            self._reload(path, text)
            if self.core.documents.get(path) is not None:
                self.core.documents.change(path, text)

    def _apply_workspace_change(self) -> None:
        self.tree_source.set_files(self.core.workspace.files())
        self.files.refresh()
        self._git.refresh()

    def _facts_changed(self, path: str) -> None:
        self.facts_events.send(path)

    def _apply_facts_change(self, path: str) -> None:
        self._refresh_marks(path)
        self.problems_source.set_file(path, self.core.facts.of(path, "diagnostic"))
        self._show_problems()

    def _refresh_marks(self, path: str) -> None:
        document = self._documents.get(path)
        if document is not None:
            facts = self.core.facts.of(path, "diagnostic")
            document.set_marks(marks_of(document.text, facts))
            self._show_coverage(path, document)

    def _show_coverage(self, path: str, document) -> None:
        """Another text than the one the tests ran keeps what its edits left of the colours."""
        lines = coverage_model.lines_in(self.core.facts.of(path, coverage_model.KIND), document.text)
        if lines is not None:
            document.set_line_coverage(*lines)

    def _start_syntax(self) -> None:
        if not prism.has_syntax:
            return
        folder = default_folder()
        if _has_definitions(folder):
            self._syntax_ready(folder)
        else:
            self._update_syntax(asked=False)

    def _update_syntax(self, *, asked: bool = True) -> None:
        if not prism.has_syntax:
            return
        folder = default_folder()
        self.status.value = "Downloading syntax definitions\u2026"
        threading.Thread(
            target=self._fetch_syntax, args=(folder, asked), name="candide-syntax", daemon=True
        ).start()

    def _fetch_syntax(self, folder: pathlib.Path, asked: bool) -> None:
        """On a background thread. A daemon thread, so closing Candide never waits for it."""
        try:
            download(folder)
        except DownloadError as error:
            _LOGGER.warning("syntax definitions offline: %s", error)
        except Exception:
            _LOGGER.exception("syntax definitions failed")
        self._post(lambda: self._syntax_ready(folder, asked))

    def _syntax_ready(self, folder: pathlib.Path, asked: bool = False) -> None:
        """`asked`: the user wants to hear of it; at start it is no news."""
        if _has_definitions(folder):
            prism.syntax_folder(folder)
        self._reapply_languages()
        if _has_definitions(folder) and asked:
            count = len(prism.syntax_names())
            self.status.value = f"{count} syntax definition{'s' if count != 1 else ''}"
        elif _has_definitions(folder):
            self._refresh_status()
        else:
            self.status.value = "Syntax definitions: offline (built-in highlighting)"

    def _reapply_languages(self) -> None:
        for path, document in self._documents.items():
            document.set_language(highlight_of(self.core, path))

    def _server_status(self, message: str) -> None:
        self.status_events.send(message)

    def _apply_status(self, message: str) -> None:
        self.server.value = message

    def _refresh_status(self) -> None:
        if self._path is None:
            self.status.value = "No file open"
        elif self._path in self._library:
            self.status.value = f"{self._path} (read-only)"
        else:
            self.status.value = status_line(self._path, not self.modified)

    def _refresh_problems(self) -> None:
        """The open file changed: its problems come first."""
        self.problems_source.set_current(self._path)
        self._show_problems()

    def _show_problems(self) -> None:
        self.problems.refresh()
        for node in self.problems_source.files():
            if node not in self._problem_files:  # new here: unfolded, once
                self._problem_files.add(node)
                self.problems.expand(node)
        self.problem_count.value = count_text(self.problems_source.all())

    def _go_to_line(self, path: str, line: int) -> None:
        self._open(path)
        document = self._documents.get(path)
        if document is not None:
            document.set_caret(line, 0)

    def _open_problem(self, fact) -> None:
        path, start = fact.location.path, fact.location.range.start
        self._open(path)
        document = self._documents.get(path)
        if document is not None:
            document.set_caret(start.line, utf16_to_byte(line_of(document.text, start.line), start.character))

    def _show_caret(self, path: str | None) -> None:
        document = self._documents.get(path) if path == self._path else None
        if document is None:
            self.caret_place.value = ""
            return
        block, byte = document.caret
        column = len(line_of(document.text, block).encode()[:byte].decode("utf-8", "ignore"))
        self.caret_place.value = f"Ln {block + 1}, Col {column + 1}"


def _is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))


def _answer(future):
    """A language server's answer, or None/[] when it failed (logged)."""
    try:
        return future.result()
    except Exception:
        _LOGGER.exception("the language server did not answer")
        return None


# The Debug menu items that ask for one field of the breakpoint on the caret's line.
_BREAKPOINT_ITEMS = {
    "Edit Breakpoint\u2026": "condition",
    "Hit Count\u2026": "hit_condition",
    "Add Log Point\u2026": "log_message",
}
_BREAKPOINT_PROMPTS = {"condition": "Condition", "hit_condition": "Hit count", "log_message": "Log message"}
_REVIEW_COMMANDS = {item.text: item.id for item in menus.REVIEW_MENU}
_BUILDTYPES = ["debug", "debugoptimized", "release", "plain"]
_MACHINE_FILES = [("Machine files", "*.ini *.txt"), ("All files", "*")]
_BUILD_COMMANDS = {
    "Build": "meson.build",
    "Test": "meson.test",
    "Reconfigure": "meson.reconfigure",
    "Wipe and Rebuild": "meson.wipe_rebuild",
}


def _value_rows(value: str) -> list[tuple[str, str]]:
    return [(line, "normal") for line in value.splitlines() or [""]]


def _displayable(text: str) -> str:
    """A file name from os.walk may hold lone surrogates (a non-UTF-8 name): show them as U+FFFD."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def build_window(core: Core, initial=None) -> prism.Model:
    source = FileTree(core.workspace.root, core.workspace.files())
    stack = CallStackSource(core.debugger, core.post, lambda: None)
    variables = VariablesSource(core.debugger, core.post, lambda: None)
    watches = WatchesSource(core.debugger, core.post, lambda: None)
    exceptions = ExceptionFiltersSource(core.exception_filters, lambda: None)
    more_source = MoreSource()
    options, targets, tests, changes, wraps = (
        OptionsTable(),
        Items(),
        Items(),
        ChangeRows(),
        Items(),
    )
    trends = TrendRows()
    test_tree = TestsTree()
    github = Items()
    problem_tree = ProblemsTree()
    pull_files = Items()
    agent_leftovers = ActionRows()
    review_rows = ActionRows()

    keys, key_problems = keys_of(core.settings.current)
    for problem in key_problems:
        _LOGGER.warning("a key in the settings is not used: %s", problem)
    keys_table = KeysTable()

    class Window(_Window):
        _keys = keys
        layout = prism.dock_layout(prism.dock_split())
        open_files = prism.list_field([])
        current_file = prism.field("")
        start_hint = prism.label(
            "Ctrl+P: open a file \u00b7 Ctrl+Shift+P: commands \u00b7 "
            "Ctrl+Shift+F: find in files \u00b7 Ctrl+Shift+O: symbols"
        )
        start_has_files = prism.field(False)
        start_files_title = prism.label("Recent files", heading=True)
        start_files = prism.list_field([])
        np_start_button = prism.button("New Project\u2026", primary=False)
        np_list_popup = prism.popup(modal=True, width=520)
        np_list_title = prism.label("New Project", heading=True)
        np_list = prism.list_field([])
        np_source = prism.text_field("", placeholder=OTHER_PLACEHOLDER)
        np_next = prism.button("Next")
        np_form_popup = prism.popup(modal=True, width=560)
        np_form_title = prism.label("", heading=True)
        np_notice = prism.label("")
        np_dest = prism.text_field("", placeholder="Destination folder")
        np_message = prism.label("")
        np_ok = prism.field(True)
        np_idle = prism.field(True)
        np_list_message = prism.label("")
        np_list_has_message = prism.field(False)
        np_create = prism.button("Create")
        np_cancel = prism.button("Cancel", primary=False)
        np_trust_popup = prism.popup(modal=True, width=480)
        np_trust_text = prism.label(trust_question("this template"))
        np_trust_yes = prism.button("Trust")
        np_trust_no = prism.button("Cancel", primary=False)
        files = prism.tree_field(source)
        symbol_more_source = more_source
        symbol_more = prism.tree_field(more_source)
        symbol_diagram = prism.Diagram()
        symbol_list_shown = prism.field(False)
        file_menu = prism.menu("&File", menus.prism_items(menus.FILE_MENU, keys))
        edit_menu = prism.menu("&Edit", menus.prism_items(menus.EDIT_MENU, keys))
        go_menu = prism.menu("&Go", menus.prism_items(menus.GO_MENU, keys))
        build_menu = prism.menu("&Build", menus.prism_items(menus.BUILD_MENU, keys))
        run_menu = prism.menu("&Run", menus.prism_items(menus.RUN_MENU, keys))
        debug_menu = prism.menu("&Debug", menus.prism_items(menus.DEBUG_MENU, keys))
        review_menu = prism.menu("Re&view", menus.prism_items(menus.REVIEW_MENU, keys))
        keys_menu = prism.menu("My Keys", menus.command_items(keys))
        has_own_keys = prism.field(bool(menus.command_items(keys)))
        st_popup = prism.popup(modal=True, width=560)
        st_title = prism.label("Settings", heading=True)
        st_theme_label = prism.label("Theme")
        st_theme = prism.choice(list(THEMES.values()))
        st_keymap_label = prism.label("Keys of")
        st_keymap = prism.choice(list(KEYMAPS.values()))
        st_format = prism.checkbox(False, "Format on save")
        st_keys_source = keys_table
        st_keys = prism.table_field(keys_table)
        st_note = prism.label(KEYS_HINT, wrap=True)
        st_close = prism.button("Close")
        debug_stack_source = stack
        debug_stack = prism.tree_field(stack)
        debug_vars_source = variables
        debug_vars = prism.tree_field(variables)
        debug_watches_source = watches
        debug_watches = prism.tree_field(watches)
        debug_exceptions_source = exceptions
        debug_exceptions = prism.tree_field(exceptions)
        has_exception_filters = prism.field(False)
        watch_input = prism.text_field("", placeholder="Add watch")
        watches_menu = prism.context_menu(["Add watch", "Remove watch", "Remove all watches"])
        debug_console_lines = prism.document()
        debug_console_input = prism.text_field("", placeholder="Evaluate in the selected frame")
        debug_paused = prism.field(False)
        build_lines = prism.document()
        wraps_lines = prism.document()
        run_lines = prism.document()
        meson_targets_menu = prism.context_menu([])
        meson_folder = prism.label("")
        meson_tabs = prism.tabs()
        meson_options_source = options
        meson_options = prism.table_field(options)
        meson_targets_source = targets
        meson_targets = prism.tree_field(targets)
        meson_tests_source = tests
        meson_tests = prism.tree_field(tests)
        wraps_rows_source = wraps
        wraps_rows = prism.tree_field(wraps)
        wraps_status = prism.button("Status")
        wraps_update = prism.button("Update")
        wraps_update_all = prism.button("Update all")
        wraps_restore = prism.button("Restore")
        wraps_redownload = prism.button("Redownload")
        wraps_query = prism.text_field("", placeholder="WrapDB name")
        wraps_add = prism.button("Add\u2026")
        wraps_confirm = prism.popup(modal=True)
        wraps_question = prism.label(REDOWNLOAD_QUESTION, wrap=True)
        wraps_yes = prism.button("Redownload")
        wraps_no = prism.button("Cancel")
        tr_chart = prism.choice([], placeholder="Chart")
        tr_back = prism.button("Back", primary=False)
        tr_title = prism.label("")
        tr_note = prism.label("", wrap=True)
        tr_in_detail = prism.field(False)
        tr_has_plot = prism.field(False)
        tr_plot = prism.plot_field()
        tr_rows_source = trends
        tr_rows = prism.table_field(trends)
        setup_popup = prism.popup(modal=True, width=480)
        setup_title = prism.label("New build folder")
        setup_name = prism.text_field(
            f"build-{_BUILDTYPES[0]}", placeholder="Folder name"
        )
        setup_buildtype = prism.choice(_BUILDTYPES, default=_BUILDTYPES[0])
        setup_native_title = prism.label("Native files")
        setup_native = prism.list_field([])
        setup_add_native = prism.button("Add\u2026")
        setup_template = prism.button("New from template")
        setup_cross_title = prism.label("Cross files")
        setup_cross = prism.list_field([])
        setup_add_cross = prism.button("Add\u2026")
        setup_options = prism.text_field(
            "", placeholder="Options: name=value name=value"
        )
        setup_go = prism.button("Set up")
        setup_cancel = prism.button("Cancel")
        rename_popup = prism.popup(modal=True, width=400)
        breakpoint_popup = prism.popup(modal=True, width=480)
        breakpoint_title = prism.label("")
        breakpoint_text = prism.text_field("", placeholder="Empty clears")
        rename_title = prism.label("")
        rename_name = prism.text_field("", placeholder="New name")
        quick_open = prism.popup(modal=True, width=640)
        quick_query = prism.text_field("", placeholder="Go to file")
        quick_results = prism.list_field([])
        status = prism.label("")
        server = prism.label("")
        git_branch = prism.label("")
        git_message = prism.text_field("", placeholder="Commit message")
        git_commit = prism.button("Commit", primary=False)
        git_fetch = prism.button(FETCH, primary=False, tooltip="Fetch")
        git_pull = prism.button(PULL, primary=False, tooltip="Pull")
        git_push = prism.button(PUSH, primary=False, tooltip="Push")
        git_more = prism.menu(MORE, ["Stage all", "Unstage all", "New pull request…"])
        pr_popup = prism.popup(modal=True, width=600)
        pr_target = prism.label("")
        pr_files = prism.label("")
        pr_files_show = prism.field(False)
        pr_base = prism.text_field("", placeholder="Default branch")
        pr_title = prism.text_field("", placeholder="Title")
        pr_body = prism.text_area("", rows=6, placeholder="Description")
        pr_draft = prism.checkbox(False, "Draft")
        pr_create = prism.button("Create")
        pr_cancel = prism.button("Cancel", primary=False)
        gh_kind = prism.radio(ISSUES, [ISSUES, PULLS, RUNS, RELEASES])
        gh_mine = prism.checkbox(False, "Mine")
        gh_refresh = prism.button("Refresh", primary=False)
        gh_new = prism.button("New issue…", primary=False)
        gh_note = prism.label("")
        gh_note_show = prism.field(False)
        gh_rows_source = github
        gh_rows = prism.tree_field(github)
        gh_popup = prism.popup(modal=True, width=640)
        gh_title = prism.text_field("", placeholder="Title")
        gh_body = prism.text_area("", rows=8, placeholder="Description")
        gh_create = prism.button("Create")
        gh_cancel = prism.button("Cancel", primary=False)
        pv_active = prism.field(False)
        pv_title = prism.label("")
        pv_note = prism.label("")
        pv_note_show = prism.field(False)
        pv_rows_source = pull_files
        pv_rows = prism.tree_field(pull_files)
        pv_send = prism.button("Submit…")
        pv_end = prism.button("Close", primary=False)
        pv_popup = prism.popup(modal=True, width=720)
        pv_place = prism.label("")
        pv_text = prism.text_area("", rows=6, placeholder="Your comment: sent with the review, not before")
        pv_may_delete = prism.field(False)
        pv_save = prism.button("Keep")
        pv_delete = prism.button("Delete", primary=False)
        pv_cancel = prism.button("Cancel", primary=False)
        pv_send_popup = prism.popup(modal=True, width=560)
        pv_summary = prism.label("")
        pv_verdict = prism.radio("Comment", list(VERDICTS))
        pv_body = prism.text_area("", rows=5, placeholder="What you think of it as a whole")
        pv_send_now = prism.button("Send")
        pv_send_cancel = prism.button("Cancel", primary=False)
        ag_session = prism.choice([], placeholder="No session")
        ag_plus = prism.button("+", primary=False, tooltip="New agent session")
        ag_header = prism.label(NO_SESSION)
        ag_auto = prism.checkbox(False, "auto", tooltip="Say yes to everything this session asks")
        ag_more = prism.menu(AGENTS_MORE, ["Review", "Merge", "Pull request…", "Discard", "Stop", "Close"])
        ag_transcript = prism.document("")
        ag_left_source = agent_leftovers
        ag_left = prism.tree_field(agent_leftovers)
        ag_has_left = prism.field(False)
        ag_busy = prism.field(False)
        ag_idle = prism.field(True)
        ag_prompt = prism.text_field("", placeholder="Ask the agent: / commands, @ files, # symbols")
        ag_cancel = prism.button("Cancel", primary=False)
        ag_matches = prism.list_field([])
        ag_matches_show = prism.field(False)
        ag_model = prism.menu("Model", [])
        ag_model_show = prism.field(False)
        ag_thought_level = prism.menu("Effort", [])
        ag_thought_level_show = prism.field(False)
        ag_mode = prism.menu("Mode", [])
        ag_mode_show = prism.field(False)
        ag_others = prism.menu(AGENTS_MORE, [])
        ag_others_show = prism.field(False)
        ag_usage = prism.label("", wrap=True)
        ag_usage_show = prism.field(False)
        ag_ask_has = prism.field(False)
        ag_ask_text = prism.label("", wrap=True)
        ag_ask_0 = prism.button("")
        ag_ask_1 = prism.button("", primary=False)
        ag_ask_2 = prism.button("", primary=False)
        ag_ask_3 = prism.button("", primary=False)
        ag_ask_show_0 = prism.field(False)
        ag_ask_show_1 = prism.field(False)
        ag_ask_show_2 = prism.field(False)
        ag_ask_show_3 = prism.field(False)
        ag_discard_popup = prism.popup(modal=True)
        ag_discard_text = prism.label("", wrap=True)
        ag_discard_yes = prism.button("Discard")
        ag_discard_no = prism.button("Cancel", primary=False)
        ag_popup = prism.popup(modal=True, width=480)
        rv_active = prism.field(False)
        rv_title = prism.label("")
        rv_keep_all = prism.button("Keep all", primary=False)
        rv_rows_source = review_rows
        rv_rows = prism.tree_field(review_rows)
        rv_done = prism.field(False)
        rv_done_text = prism.label(ALL_REVIEWED)
        rv_discard = prism.button("Discard", primary=False)
        ag_past = prism.choice([NEW_SESSION])
        ag_is_new = prism.field(True)
        ag_agent = prism.choice([], placeholder="Agent")
        ag_place = prism.choice(["folder", "worktree"], default="folder")
        ag_issue = prism.label("")
        ag_issue_show = prism.field(False)
        ag_may_continue = prism.field(True)
        ag_new_auto = prism.checkbox(False, "Auto-approve")
        ag_start = prism.button("Start")
        ag_cancel_new = prism.button("Cancel", primary=False)
        git_rows_source = changes
        git_rows = prism.tree_field(changes)
        trust_popup = prism.popup(modal=True)
        trust_text = prism.label(TRUST_QUESTION)
        trust_yes = prism.button("Trust")
        trust_no = prism.button("Not now", primary=False)
        git_menu = prism.context_menu([])
        discard_popup = prism.popup(modal=True)
        discard_text = prism.label("")
        discard_yes = prism.button("Discard")
        discard_no = prism.button("Cancel", primary=False)
        files_menu = prism.context_menu([])
        editor_menu = prism.context_menu(editor_items())
        problems_menu = prism.context_menu(output_items(copy_selection=True, clear=False))
        console_menu = prism.context_menu(output_items(copy_selection=True, clear=True))
        build_output_menu = prism.context_menu(output_items(copy_selection=True, clear=True))
        run_output_menu = prism.context_menu(output_items(copy_selection=True, clear=True))
        debug_console_menu = prism.context_menu(output_items(copy_selection=True, clear=True))
        file_name_popup = prism.popup(modal=True, width=400)
        file_name_title = prism.label("")
        file_name = prism.text_field("", placeholder="Name")
        delete_confirm = prism.popup(modal=True)
        delete_text = prism.label("")
        delete_yes = prism.button("Delete")
        delete_no = prism.button("Cancel")
        tests_source = test_tree
        tests_rows = prism.tree_field(test_tree)
        tests_menu = prism.context_menu([])
        tests_run = prism.button("Run all", tooltip="Run every pytest test of the project")
        tests_run_failed = prism.button("Run failed", primary=False)
        tests_find = prism.button("Find", primary=False, tooltip="Look for new tests, without running any")
        tests_stop = prism.button("Stop", primary=False)
        tests_coverage = prism.checkbox(
            False, "Coverage", tooltip="Also show in the editors which lines the tests ran (needs pytest-cov)"
        )
        tests_failed_only = prism.checkbox(False, "Failed only")
        tests_summary = prism.label("")
        tests_idle = prism.field(True)
        tests_busy = prism.field(False)
        problems_source = problem_tree
        problems = prism.tree_field(problem_tree)
        problem_count = prism.label("")
        caret_place = prism.label("")
        console_lines = prism.document()
        console_input = prism.text_field("", placeholder='Python: core, run("command")')
        tree_events = prism.channel(0)
        facts_events = prism.channel("")
        status_events = prism.channel("")
        calls = prism.channel(0)

    return Window(core, source, initial)
