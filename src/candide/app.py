"""The Candide window: files on the left, editors in the middle, problems below."""

import concurrent.futures
import contextvars
import functools
import logging
import pathlib
import queue
import re
import threading
from collections.abc import Callable

import prism

from candide.agents.issue_prompt import selection_task
from candide.core import (
    navigation,
    pasted_pictures,
    server_choice,
    setup,
    text_edits,
    tools,
)
from candide.core.build_system import (
    NO_TARGETS,
    NOTHING_TO_BUILD,
)
from candide.core.core import Core
from candide.core.documents import NotTextError
from candide.core.files import save_text
from candide.core.indent import Indent, editorconfig, indent_of
from candide.core.languages import Server
from candide.core.location import Location, Range, byte_to_utf16, utf16_to_byte
from candide.core.mermaid import block_index_at, mermaid_blocks, parse
from candide.core.on_save import tidied
from candide.core.page_drawings import DIAGRAM, diagram_at, with_drawings
from candide.core.page_notes import as_github
from candide.core.panels import across, shown, without
from candide.core.recent import RecentFiles, RecentFolders
from candide.core.workspace import is_network_path, names_a_project_file
from candide.core.wrapping import wraps
from candide.plugins import coverage_model
from candide.plugins.hdl_project import is_source
from candide.ui import (
    breakpoint_marks,
    cell_exports,
    describe_side,
    hints,
    menus,
    panel_icons,
)
from candide.ui.agents_window import AgentsSide
from candide.ui.arduino_window import ArduinoSide
from candide.ui.assembly_tab import ASSEMBLY_KEY, AssemblySide
from candide.ui.at_caret import AtCaret
from candide.ui.blocks_tab import BLOCKS_KEY, BlocksSide
from candide.ui.board_window import BoardSide
from candide.ui.bookmarks_window import BookmarksSide
from candide.ui.changing import Changing
from candide.ui.check_side import CheckSide
from candide.ui.chip_tab import CHIP_KEY, ChipSide
from candide.ui.ci_window import is_run_key
from candide.ui.clipboard import copy_text
from candide.ui.code_font import CodeFont
from candide.ui.commit_checks_offer import CommitChecksOffer
from candide.ui.compare_files import FileComparison
from candide.ui.console_window import ConsoleSide
from candide.ui.context_menus import (
    editor_items,
    selected_lines,
    selected_text,
    selected_words,
    tab_items,
)
from candide.ui.crate_offer import CrateOffer
from candide.ui.cube_offer import CubeOffer
from candide.ui.debug_window import DebugSide
from candide.ui.describe_side import DescribeSide
from candide.ui.diagnostic_hover import diagnostic_rows, hover_text, line_text
from candide.ui.diagram_export import ExportMenu
from candide.ui.diagram_tab import DiagramTabs, is_diagram_key
from candide.ui.disk_changes import changed_texts
from candide.ui.dropped_files import take_dropped
from candide.ui.editor_lsp import (
    EditorLsp,
    byte_position,
    is_outside,
    line_of,
    lines_of,
    location_at,
)
from candide.ui.editor_settings import follow_settings
from candide.ui.extract_side import ExtractSide
from candide.ui.failures import FailureSide
from candide.ui.file_looks import highlight_of, is_markdown
from candide.ui.file_moves import FileMoves
from candide.ui.file_pages import FilePages, is_page_key
from candide.ui.files import FileTree
from candide.ui.files_window import FilesSide
from candide.ui.find_errors_window import FindErrorsSide
from candide.ui.fitted_lists import fitted_tree
from candide.ui.fitting_panels import FittingPanels
from candide.ui.folded_code import FoldedCode
from candide.ui.folder_offer import FolderOffer
from candide.ui.git_window import GitSide
from candide.ui.github_window import GitHubSide, is_github_key
from candide.ui.go_to_place import LINE_PREFIX
from candide.ui.going import Going
from candide.ui.grow_selection import GrowSelection
from candide.ui.herdr_window import HerdrSide
from candide.ui.http_window import HttpRequests
from candide.ui.image_offer import ImageOffer
from candide.ui.kept_edits import KeptEdits
from candide.ui.kept_layout import START, KeptLayout
from candide.ui.kept_rows import TAKE_BACK
from candide.ui.kept_versions import KeptVersions
from candide.ui.kernel_names import KernelNames
from candide.ui.library_files import LibraryFiles
from candide.ui.marks_side import MarksSide
from candide.ui.memory_window import MemorySide
from candide.ui.menu_bar import MenuBar
from candide.ui.meson_window import MesonSide
from candide.ui.module_map_tab import MODULES_KEY, ModuleMapSide
from candide.ui.monitor_window import MonitorSide
from candide.ui.names_offer import NamesOffer
from candide.ui.names_offered import NamesOffered, opens_after
from candide.ui.needed_imports import NeededImports
from candide.ui.neovim_window import NeovimSide
from candide.ui.new_project import NewProjectFields, NewProjectSide
from candide.ui.busy_rings import BusyRings
from candide.ui.news import NewsSide
from candide.ui.notebook_tools import NotebookTools
from candide.ui.notebook_window import NotebookSide
from candide.ui.offers import Offer, Offers
from candide.ui.open_name import OpenName
from candide.ui.other_places import OtherPlaces
from candide.ui.outline_window import OutlineSide
from candide.ui.own_commands_window import OwnCommandsSide
from candide.ui.page_links import follow, line_of_fragment, open_web
from candide.ui.page_pictures import PagePictures
from candide.ui.palette import PROMPT, summary
from candide.ui.papers_side import PapersSide
from candide.ui.peek_side import PeekSide
from candide.ui.project_tools import ProjectTools
from candide.ui.profile_tab import PROFILE_KEY, ProfileSide
from candide.ui.progress_side import ProgressSide
from candide.ui.project_changes import ProjectChanges
from candide.ui.pull_review_window import PullReviewSide, is_pull_key
from candide.ui.python_window import PythonSide
from candide.ui.quick_open_window import QuickOpenSide
from candide.ui.quit_window import QuitSide
from candide.ui.release_window import is_release_key
from candide.ui.renaming_side import Renaming
from candide.ui.review_window import ReviewSide
from candide.ui.rst_pages import RstPages, is_rst
from candide.ui.run_window import RunSide
from candide.ui.script_results import ScriptResults
from candide.ui.search import Hit
from candide.ui.search_window import SearchSide
from candide.ui.server_offer import ServerOffer
from candide.ui.served_offer import ServedOffer
from candide.ui.server_looks import ServerLooks
from candide.ui.settings_window import SettingsSide, apply_look, is_light, keys_of
from candide.ui.setup_window import SetupSide
from candide.ui.snippets_window import SnippetsSide
from candide.ui.spelling_side import SpellingSide
from candide.ui.start_tab import START_KEY, StartTab
from candide.ui.start_window import shown as shown_folder
from candide.ui.struct_layout_side import StructLayoutSide
from candide.ui.suggestions_side import SuggestionsSide
from candide.ui.symbol_graph_panel import (
    SymbolGraphPanel,
)
from candide.ui.symbols import (
    FILE_PREFIX,
    WORKSPACE_PREFIX,
)
from candide.ui.syntax_side import SyntaxSide
from candide.ui.tab_titles import TOOL_TITLES, is_dynamic_key, title_of_tab
from candide.ui.tabs import TabsSide, reads_files
from candide.ui.terminal_window import TerminalSide
from candide.ui.test_switch import TestSwitch
from candide.ui.tests_panel import ASK, NO_TESTS, TestsSide
from candide.ui.tidy_code import TidyCode
from candide.ui.tidy_fixes_side import TidyFixesSide
from candide.ui.timing_tab import COMMAND as _TIME
from candide.ui.timing_tab import TIMING_KEY, TimingSide
from candide.ui.timeline_tab import TIMELINE_KEY, TimelineSide
from candide.ui.trends_panel import TRENDS_KEY, TrendsSide
from candide.ui.unbuilt_file import UnbuiltFile
from candide.ui.unsaved import Unsaved
from candide.ui.value_page import is_value_key
from candide.ui.versions_side import VersionsSide
from candide.ui.waves_tab import WAVES_KEY, WavesSide
from candide.ui.window_commands import register_window_commands
from candide.ui.window_fields import with_fields
from candide.ui.window_tab import COMMAND as _WINDOW_PICTURE
from candide.ui.window_tab import WINDOW_KEY, WindowSide
from candide.ui.window_tools import WindowTools
from candide.ui.workflows_offer import WorkflowsOffer
from candide.ui.wraps_window import WrapsSide

_LOGGER = logging.getLogger(__name__)
_PLACE = re.compile(r"^(.*):(\d+):(\d+)$")
NEWS_SECONDS = 20.0  # what a language server had to say stays in the status bar
_STOP_SECONDS = 5  # for a busy window to say whether it would lose something
_MOST_MORE_SYMBOLS = 12  # rows of the symbol graph's list: the diagram keeps the rest of the column
_CHOOSE_SERVER = "language.choose_server"
_INSTALL_SERVER = "language.install_server"
_UPDATE_SERVERS = "language.update_servers"
# these three set the status themselves, on the UI thread, when they switch servers
_SETS_OWN_STATUS = (_CHOOSE_SERVER, _WINDOW_PICTURE, _TIME)
_INSTALLED = {_INSTALL_SERVER: "The language server is installed", "debug.install_adapter": "The debugger is installed"}
# a run's outcome is the status as it is: "stopped", "exited with code 0"
# Posted window commands that run code, build, debug or download: an agent must ask first.
_LACKING = "setup.lacking"  # the offer to get what the last command needed
_BUILDS = (".build", ".build_target", ".wipe_rebuild", ".setup", ".setup_preset", ".reconfigure")
_RUN_COMMANDS = (
    "run.file", "run.target", "run.own", "run.again", "run.profile_file", "run.profile_target", "run.profile_compiling", "run.sizes", "run.open_profile", "python.create_environment", "window.stop",
    "tests.run", "tests.run_failed", "tests.find", "tests.stop",
    "image.run",
)
# a debug command's answer is a problem to show; a start or a step shows through the debug state
_DEBUG_COMMANDS = (
    "debug.file",
    "debug.target",
    "debug.test",
    "debug.running",
    "debug.continue",
    "debug.step_over",
    "debug.step_into",
    "debug.step_out",
    "debug.step_over_instruction",
    "debug.step_instruction",
    "debug.pause",
    "debug.restart",
    "debug.run_to_cursor",
    "debug.set_value",
)


_TEST_ITEMS = {
    "Run All Tests": TestsSide.run,
    "Run Failed Tests": TestsSide.run_failed,
    "Run Test at Cursor": TestsSide.run_at_caret,
}


def status_line(path: str, saved: bool) -> str:
    return f"{path}" + ("" if saved else " (modified)")


_MOST_HEADERS = 8  # kept at the top of an editor: namespaces, a class, a function and its blocks


class _Window(NewProjectFields):
    def __init__(self, core: Core, tree_source: FileTree, initial=None):
        super().__init__()
        self._unsubscribers = []
        self._others_panels = {name for name, *_ in core.panels.dock_panels()}
        try:
            self._set_up(core, tree_source, initial)
        except Exception:
            self._leave_half_built()
            raise
        core.window = self

    def _leave_half_built(self) -> None:
        """The core is as before: the next window has a chance."""
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        if self.core.agents is not None:
            self.core.agents.disconnect()
        self._leave_core()

    def _set_up(self, core: Core, tree_source: FileTree, initial) -> None:
        self.core = core
        self.tree_source = tree_source
        self._said: tuple[str, str] | None = None  # to say of a file that opens, and until another is the current one
        self._path: str | None = None
        self._going, self._changing, self._renaming = Going(self), Changing(self), Renaming(self)
        self._marks, self._syntax, self._library_files = MarksSide(self), SyntaxSide(self), LibraryFiles(self)
        self._kept_layout = KeptLayout(self)
        self._modified = Unsaved(self._unsaved_changed)
        self._documents: dict[str, object] = {}
        self._wrapped: dict[str, bool] = {}  # the files the user chose it for: whether long lines wrap
        self._names: dict[str, OpenName] = {}  # of the same files: what their documents' callbacks go by
        self._open_paths: set[str] = set()
        self.may_reopen = False  # whether whoever runs this window opens it again when `reopening`
        self.reopening = False
        self._library: set[str] = set()  # absolute paths of files outside the workspace, read-only
        self._recent_files = RecentFiles(core.workspace.root, core.persist_dir)
        self._folded = FoldedCode(self)
        self._kept_edits = KeptEdits(self)
        self._problem_files: set[int] = set()  # the rows already unfolded once
        # simplify: one command at a time; a second waits for the first. Cancel or run
        # side by side once a command takes long enough for that to matter.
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
        self.is_ending = False  # it runs a little longer, and shows nothing new
        self._calls: queue.SimpleQueue = queue.SimpleQueue()
        self._logic_thread: int | None = None  # known once a posted call has run on it
        self._lsp = EditorLsp(core.code_model, core.documents, self._post)
        self._place = AtCaret(core.code_model, self._post)
        self._looks = ServerLooks(core.code_model, core.documents, self._post)
        self._spelling = SpellingSide(self)
        self._suggestions = SuggestionsSide(self)
        self._papers = PapersSide(self)
        self._scripts = ScriptResults(self)
        self._http = HttpRequests(self)
        self._jumps = navigation.History()
        self._quick = QuickOpenSide(self)
        self._last_panel = "files"  # folded out last
        self._slid_over = ""  # the panel a program's output unfolded over the files, by itself
        self._leaving = threading.Lock()  # between a call posted and the window that stops running them
        core.set_poster(self._post_for_core)
        core.on_ui_thread = lambda: threading.get_ident() == self._logic_thread
        register_window_commands(core)
        self._tools = WindowTools(self)
        core.current_line = self._caret_line
        core.panels.add("files", "Files", self._build_files, area="left", icon=panel_icons.FILES)
        self._outline = OutlineSide(self)
        self._bookmarks = BookmarksSide(self)
        core.panels.add("problems", "Problems", self._marks.build_problems, area="bottom", icon=panel_icons.PROBLEMS)
        self._rings = BusyRings(self.layout, self._post)
        self._search = SearchSide(self)
        self._consoles = ConsoleSide(self)
        self._progress = ProgressSide(self)
        self._debug = DebugSide(self)
        self._notebook_tools = NotebookTools(self)
        self._notebooks = NotebookSide(self, markdown=highlight_of(core, "a.md"))
        self._memory = MemorySide(self)
        self._trends = TrendsSide(self)
        self._modules = ModuleMapSide(self)
        self._assembly = AssemblySide(self)
        self._symbols: SymbolGraphPanel | None = None
        self._setup_symbol_graph()
        self._diagram_tabs: DiagramTabs | None = None
        self._setup_diagram_tabs()
        self._tests: TestsSide | None = None
        self._meson = MesonSide(self)
        self._arduino = ArduinoSide(self)
        self._project_tools = ProjectTools(self)
        self._waves = WavesSide(self)
        self._blocks = BlocksSide(self)
        self._chip = ChipSide(self)
        self._profile = ProfileSide(self)
        self._window_tab = WindowSide(self)
        self._timing = TimingSide(self)
        self._timeline = TimelineSide(self)
        self._runs = RunSide(self)
        self._own_commands = OwnCommandsSide(self)
        self._watched_runs = FindErrorsSide(self)
        self._check = CheckSide(self)
        self._snippets = SnippetsSide(self)
        self._file_pages = FilePages(self)
        self._comparison = FileComparison(self)
        self._own_names = NamesOffered(self)
        self._project_tools.start()
        self._terminals = TerminalSide(self)
        if prism.has_terminal:
            core.run_in_terminal = self._terminals.run
        self._herdr = HerdrSide(self)
        self._quitting = QuitSide(self)
        self._tabs = TabsSide(self)
        self._kept = KeptVersions(self)
        self._grow = GrowSelection(self)
        self._extract = ExtractSide(self)
        self._describe = DescribeSide(self)
        self._tidy_fixes = TidyFixesSide(self)
        self._test_switch = TestSwitch(self)
        self._other_places = OtherPlaces(self)
        self._peek = PeekSide(self, functools.partial(highlight_of, core))
        self._edited_places = navigation.EditedPlaces()
        self._imports = NeededImports(self)
        self._kernel_names = KernelNames(self._post)
        self._tidy_code = TidyCode(self)
        self._git = GitSide(self, core.workspace.root)
        self._versions = VersionsSide(self)
        self.light = is_light(core.settings.current)  # what pictures are drawn for
        self._agents = AgentsSide(self)
        self._news = NewsSide(self)
        self._monitor = MonitorSide(self, core.monitor) if core.monitor is not None else None
        self._board = BoardSide(self)
        self._failures = FailureSide(self, self._agents.start_for if core.agents is not None else None)
        self._offers = Offers(self)
        self._workflow_offer = WorkflowsOffer(self)
        self._names_offer = NamesOffer(self)
        self._served_offer = ServedOffer(self)
        self._commit_checks = CommitChecksOffer(self)
        self._cube = CubeOffer(self)
        self._crates = CrateOffer(self)
        self._folder_offer = FolderOffer(self)
        self._server_offer = ServerOffer(self)
        self._image_offer = ImageOffer(self)
        self._setup = SetupSide(self)
        self.gh_setup.observe(lambda _clicks: self._setup.show())
        self._python = PythonSide(self, core.python_envs) if core.python_envs is not None else None
        self._github: GitHubSide | None = None
        self._pulls: PullReviewSide | None = None
        if self._git.git is not None and core.change_review is not None:  # a trusted folder's
            self._pulls = PullReviewSide(self, self._git.github, lambda path: highlight_of(core, path), open_web)
        if self._pulls is not None and self._git.github.on_github():
            give = self._agents.start_for if core.agents is not None else None
            self._github = GitHubSide(self, self._git.github, self._pulls, give=give)
        self._review = ReviewSide(self, lambda path: highlight_of(core, path))
        self._wraps = WrapsSide(self)
        self._neovim = NeovimSide(self)
        self._new_project = NewProjectSide(self, self._post, self.status)
        self._code_font = CodeFont()
        self._settings = SettingsSide(self)
        self._unsubscribers.append(core.settings.observe(self._settings_changed))
        self._indents: dict[str, Indent] = {}
        # Each open Markdown or reStructuredText file rendered, shown beside its editor.
        self._rendered: dict[str, object] = {}
        self._page_pictures = PagePictures(self)
        self._rst_pages = RstPages(self)
        # What F2 renames: where the caret was, and the word there.
        self._rename_at = None
        self._fitting = FittingPanels(self)
        self._unbuilt = UnbuiltFile(self)
        self._layouts = StructLayoutSide(self)
        self.layout.value, places = self._kept_layout.initial_layout()
        places["closed"] = self._kept_layout.closed_with_held_back(self.layout.value, places)
        for part, value in places.items():
            setattr(self.layout, part, value)
        self._unsubscribers.append(core.workspace.observe(self._workspace_changed))
        self._unsubscribers.append(
            core.breakpoints.observe(
                lambda path, _lines: self._post(lambda: self._show_breakpoints(path))
            )
        )
        self._facts_waiting: dict[str, None] = {}  # files with new facts, in the order they came
        self._facts_lock = threading.Lock()
        self._unsubscribers.append(core.facts.observe(self._marks.facts_changed, kinds=("diagnostic", coverage_model.KIND)))
        self._news_leaves = threading.Timer(0, lambda: None)
        self._unsubscribers.append(core.observe_status(self._server_status))
        self._unsubscribers.append(lambda: self._news_leaves.cancel())
        self._unsubscribers.append(core.output.observe(self._consoles.output_arrived, past=self._consoles.show_past))
        self._unsubscribers.append(core.output.observe(self._progress.output_arrived, past=self._progress.output_arrived))
        self._unsubscribers.append(core.output.observe(self._served_offer.output_arrived))
        self._unsubscribers.append(
            core.workspace.observe_model(self._build_folder_changed)
        )
        self.wraps_rows.observe_activate(self.wraps_rows_source.activate)
        self._meson.refresh()
        self.tree_events.observe(lambda _value: self._apply_workspace_change())
        self.status_events.observe(self._apply_status)
        self.calls.observe(lambda _value: self._run_next())
        self.current_file.observe(self._current_changed)
        self.open_files.observe_remove(self._tab_removed)
        self._changes = ProjectChanges(self)
        self._menu_bar = MenuBar(self, self._keys)
        self.keys_menu.on_choice(lambda name: self._command_action(name)())
        self.files.observe_activate(self._activated)
        self.rename_name.on_submit(self._renaming.rename)
        self._files = FilesSide(self)
        self._moves = FileMoves(self)
        self.editor_menu.on_open(self._editor_menu_items)
        self.editor_menu.on_choice(self._editor_menu_choice)
        self.problems_menu.on_choice(self._marks.problems_menu_choice)
        self.problems_menu.on_open(self._marks.problems_menu_items)
        self.unsaved.observe(lambda _clicks: self._tabs.save_all())
        self._refresh_status()
        self._start = StartTab(self, self._keys)
        self._git.start()
        self._versions.start()
        self._agents.start()
        if self._python is not None:
            self._python.refresh()
        self._board.start()
        self._setup.start()
        self._terminals.start()
        if self._github is not None:
            self._github.start()
        if core.plugin_failures:
            name, why = core.plugin_failures[0]
            self._post(lambda: core.set_status(f"{name} is not used: {why}"))
        self._syntax_downloads = self._syntax_asked = False
        self._syntax.start_syntax()
        self._settings_changed(core.settings.current)  # PRISM starts dark, with a page's margins
        prism.on_theme_change(self._theme_changed)
        for fact in core.facts.all(coverage_model.KIND):
            self.tree_source.set_coverage(fact.location.path, coverage_model.counts([fact]))
        self.files.expand(self.tree_source.root_at(0))
        self.problems_source.open, self.problems_source.open_place = self._marks.open_problem, self._marks.open_noted_place
        self.problems.observe_activate(self.problems_source.activate)
        # Kept from the last session, in a folder a cloned project could ship.
        self.problems_source.set_all(
            [fact for fact in core.facts.all("diagnostic") if names_a_project_file(fact.location.path)]
        )
        self._marks.show_problems()
        self._show_recent()
        self._kept_edits.start(functools.partial(self._reopen_files, self._kept_layout.saved_files()))
        if initial is not None:
            self._open(str(initial))

    @property
    def current_path(self) -> str | None:
        return self._path

    def _current_document(self):
        """The document of the current file, else None."""
        return self._documents.get(self._path) if self._path else None

    @property
    def current_text(self) -> str:
        document = self._current_document()
        return document.text if document is not None else ""

    @property
    def current_language(self) -> str:
        document = self._current_document()
        return document.language if document is not None else ""

    @property
    def modified(self) -> bool:
        return self._path is not None and self._path in self._modified

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.menu_bar(lambda: self._menu_bar.build(vb)),
                vb.popup(self.quick_open, self._quick.build),
                vb.popup(self.setup_popup, self._meson.form.build),
                vb.popup(self.rename_popup, self._renaming.build_rename),
                vb.popup(self.log_branch_popup, self._git.build_branch),
                vb.popup(self.cm_popup, self._git.build_commit_message),
                vb.popup(self.sa_popup, self._git.build_aside),
                vb.popup(self.breakpoint_popup, self._debug.build_breakpoint),
                vb.popup(self.value_popup, self._debug.build_value),
                vb.popup(self.trust_popup, self._git.build_trust),
                vb.popup(self.discard_popup, self._git.build_discard),
                vb.popup(self.file_name_popup, self._files.build_name),
                vb.popup(self.delete_confirm, self._files.build_delete),
                vb.popup(self.pc_popup, self._changes.build),
                vb.popup(self.se_replace_popup, self._search.build_question),
                vb.popup(self.pr_popup, self._git.build_pull_request),
                self._github and vb.popup(self.gh_popup, self._github.build_new),
                self._pulls and vb.popup(self.pv_send_popup, self._pulls.build_send),
                vb.popup(self.qt_popup, self._quitting.build),
                vb.popup(self.ct_popup, self._tabs.build),
                vb.popup(self.tm_name_popup, self._terminals.build_name),
                vb.popup(self.tm_confirm, self._terminals.build_confirm),
                vb.popup(self.hd_popup, self._herdr.build_start),
                vb.popup(self.hd_target_popup, self._herdr.build_target),
                vb.popup(self.wraps_confirm, self._wraps.build_confirm),
                vb.popup(self.ag_popup, self._agents.build_new),
                vb.popup(self.ag_discard_popup, self._agents.build_discard),
                self._new_project.build(vb),
                vb.popup(self.st_popup, self._settings.build),
                vb.popup(self.su_popup, self._setup.build),
                self._python and vb.popup(self.py_popup, self._python.build),
                vb.popup(self.ro_popup, self._runs.build),
                vb.popup(self.oc_popup, self._own_commands.build),
                vb.popup(self.sn_popup, self._snippets.build),
                vb.popup(self.pk_popup, self._peek.build),
                self._offers.build(vb),
                vb.with_bar(self.debug_bar, lambda: self._build_dock(vb), lambda: self._debug.build_bar(vb)),
                vb.status_bar(
                    lambda: (
                        vb.widget(self.start_button),
                        vb.widget(self.status),
                        vb.widget(self.git_branch),
                        vb.widget(self.server),
                        self._progress.build(vb),
                        vb.spacer(),
                        vb.visible_if(self.has_unsaved, lambda: vb.widget(self.unsaved)),
                        vb.visible_if(self.bl_there, lambda: vb.widget(self.bl_line)),
                        vb.visible_if(self.nv_there, lambda: vb.widget(self.nv_mode)),
                        vb.widget(self.problem_count),
                        vb.widget(self.caret_place),
                        vb.visible_if(self.py_there, lambda: vb.widget(self.py_state)),
                    )
                ),
            )
        )

    def _build_dock(self, vb) -> None:
        vb.dock(
            self.layout,
            self._panels(),
            documents=self.open_files,
            document=self._build_document,
            title=self._tab_title,
            tooltip=self._tab_tooltip,
            tab_menu=self._tab_menu,
            on_tab_menu=self._tab_menu_chosen,
            start=(START, "Start", self._start.build),
            current=self.current_file,
        )

    def save_current(self) -> None:
        self._save()

    def files_dropped(self, paths: list[str], _x: float, _y: float) -> None:
        self._post(lambda: take_dropped(self, paths))

    def open_file(self, path: str) -> None:
        """Any thread: opens `path` on the logic thread."""
        self._post(lambda: self._open(path))

    def _post(self, call, owed: bool = False) -> bool:
        """Any thread: runs `call` on the logic thread. An `owed` one, that somebody waits for, runs
        even if the window closes first. False, and nothing is posted, once the window has closed."""
        with self._leaving:
            if self._closed:
                return False
            self._calls.put((call, owed))
        # The message takes its place after the values this thread has set. The call itself runs once they
        # are applied: among them, others would see what it did before the window shows it.
        if not prism.post(lambda: self.calls.send(0)):
            self.calls.send(0)
        return True

    def _post_for_core(self, call) -> None:
        if not self._post(call, owed=True):
            self.core.post(call)

    def _run_next(self) -> None:
        """One call for each post, not all there are: a later one may come after a value that is still on its way."""
        self._logic_thread = threading.get_ident()
        try:
            call, _owed = self._calls.get_nowait()
        except queue.Empty:
            return
        call()

    def _leave_core(self) -> None:
        """What the window lent the core goes; what was posted and is owed runs now."""
        self.core.window_left()
        with self._leaving:
            self._closed = True
        while not self._calls.empty():
            call, owed = self._calls.get_nowait()
            if owed:
                try:
                    call()
                except Exception:
                    _LOGGER.exception("a call failed while the window closed")
        for name in {name for name, *_ in self.core.panels.dock_panels()} - self._others_panels:
            self.core.panels.remove(name)

    def _menu_chosen(self, label: str) -> None:
        action = {
            "Save": self._save,
            "New Project\u2026": self._new_project.show_list,
            "Open Folder\u2026": lambda: prism.choose_files(self._folder_picked, kind="folder", title="Open Folder"),
            "Open Recent\u2026": self._choose_recent_folder,
            "Go to File\u2026": self._quick.show,
            "Command Palette\u2026": lambda: self._quick.show(PROMPT),
            "Find in Files\u2026": self._search.show,
            "Replace in Files\u2026": lambda: self._search.show(replacing=True),
            "Settings\u2026": self._settings.show,
            "Update from Template": self._new_project.update_project,
            "Set Up Tools\u2026": self._setup.show,
            "New File\u2026": self._files.new_file,
            "Open as Log": lambda: self._file_pages.open_as_log(self.current_path),
            "Compare With\u2026": lambda: self._comparison.ask(self.current_path),
            "Compare With Clipboard": self._comparison.with_clipboard,
            "Deleted Files\u2026": self._kept.show_deleted,
        }.get(label)
        if action is None:
            self._tabs.chosen(label)
        else:
            action()

    def _folder_picked(self, folders: list[str], error: str) -> None:
        if error:
            self.status.value = error
        elif folders:
            self._new_project.launch(pathlib.Path(folders[0]))

    def _choose_recent_folder(self) -> None:
        here = pathlib.Path(self.core.workspace.root).resolve()
        folders = {shown_folder(folder): folder for folder in RecentFolders().folders() if folder != here}
        self._choose(
            list(folders),
            lambda label: self._new_project.launch(folders[label]),
            "Open which folder, in a window of its own?",
            "No other folder was opened yet: File > Open Folder opens one",
        )

    @property
    def _recent(self) -> list[str]:
        return self._recent_files.paths()

    def _show_recent(self) -> None:
        self._start.show_files(self._recent)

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
            "The language server of this kind of file",
        )

    def _pick_server(self, language: str, name: str):
        """A missing server is installed first, by Candide or by the user, then used. Returns the command's future,
        None when the user is to do it."""
        server = server_choice.named(self.core.languages.get(language), name)
        if (server.installable or server.get) and not server_choice.installed(server):
            return self._get_server(language, server)
        return self._run_command(_CHOOSE_SERVER, language=language, server=name)

    def _install_server(self) -> None:
        """The current file's language server is installed, then used."""
        language = self._file_language()
        if language is not None:
            self._get_server(language.name, server_choice.chosen(language))

    def _get_server(self, language: str, server: Server):
        if server.installable or not server.get:
            return self._install(language, server.name)
        self.core.settings.set_entry("servers", language, server.name)
        return self._setup.do(setup.server_fix(language, server))

    def _install(self, language: str, server: str):
        """Installs `server` on its own worker. A second install of the same server while the
        first runs is ignored."""
        if server in self._installing:
            self.status.value = f"Already installing {server}\u2026"
            return None
        self._installing.add(server)
        future = self._run_command(
            _INSTALL_SERVER, worker=self._installer, language=language, server=server
        )
        future.add_done_callback(
            lambda _future: self._post(functools.partial(self._installing.discard, server))
        )
        return future

    def _open_text(self, path: str) -> str | None:
        document = self.core.documents.get(path)
        return document.text if document is not None else None

    def _go_to_hit(self, hit: Hit) -> None:
        here = self._here()
        if here is not None:
            self._jumps.jumped(here)
        self._open(hit.path)
        document = self._documents.get(hit.path)
        if document is not None:
            document.jump_to(hit.line, hit.byte)

    def _run_command(self, name: str, /, *, worker=None, **args):
        self.status.value = f"{menus.said(name)}\u2026"
        self._offers.withdraw(_LACKING)
        future = self._submitted(name, worker or self._runner, args)
        future.add_done_callback(
            lambda future: self._post(lambda: self._command_done(name, future, functools.partial(self._run_command, name, worker=worker, **args)))
        )
        return future

    def _submitted(self, name: str, worker, args: dict) -> concurrent.futures.Future:
        """What reads the project's files finds there what the editors show."""
        if reads_files(name):
            try:
                self._tabs.save_edited()
            except OSError as error:
                refused: concurrent.futures.Future = concurrent.futures.Future()
                refused.set_exception(error)
                return refused
        return worker.submit(contextvars.copy_context().run, self.core.commands.run, name, **args)

    def _offer_what_lacks(self, error: str) -> None:
        """A command that needs a program says where to get it; here is the way there."""
        if "Set Up Tools" in error:
            said = error.partition(": ")[0]
            self._offers.make(Offer(_LACKING, f"{said[:1].upper()}{said[1:]}.", "Set Up Tools\u2026", lambda: self._setup.show(), "Not now", kept=False, first=True))

    def _command_done(self, name: str, future, again: Callable[[], object] = lambda: None) -> None:
        if self._arduino.done(name, future, again):
            return
        try:
            result = future.result()
        except tools.InstallError as error:  # the message names the server and pip's last line
            self.status.value = str(error)
            return
        except Exception as error:
            if type(error).__module__.partition(".")[0] != "candide":  # else it is what a command says on purpose
                _LOGGER.exception("command %s failed", name)
            self.status.value = f"{menus.said(name)} failed: {error}"
            self._offer_what_lacks(str(error))
            return
        if getattr(result, "out_of_memory", False):
            self._meson.lacked_memory(again)
        if self._python is not None and name.endswith(_BUILDS) and (modules := getattr(result, "not_found", ())):
            self._python.lacks("The build needs", modules, again, lambda: self._python.build_again(again))
        if name in _RUN_COMMANDS:
            self.status.value = summary(result)
        elif name == "project.update":
            self.status.value = f"{menus.said(name)}: {result['said']}"
            if result["changed"]:
                self._reveal_panel("git")
        elif name in _INSTALLED:
            self.status.value = _INSTALLED[name]
            self._setup.look()
        elif name in _DEBUG_COMMANDS:
            if isinstance(result, str):
                self.status.value = result
        elif name not in _SETS_OWN_STATUS:  # a switch sets its own status on the UI thread
            self.status.value = f"{menus.said(name)}: {summary(result)}"

    def _go_chosen(self, label: str) -> None:
        action = {
            "Go to Definition": self._going.go_to_definition,
            "Go to Declaration": self._going.go_to_declaration,
            **{label: functools.partial(self._other_places.act, label) for label in ("Go to Implementation", "Go to Type Definition")},
            "Show Definition Here": self._peek.ask,
            "Manual Page": self._show_manual_page,
            "Last Edit": self._going.go_to_last_edit,
            "Find References": self._going.find_references,
            "Switch Header/Source": self._going.switch_header_source,
            "Switch Code/Test": self._test_switch.go,
            "Rename Symbol\u2026": self._renaming.show_rename,
            "Go to Symbol in File\u2026": functools.partial(
                self._quick.show, FILE_PREFIX
            ),
            "Go to Symbol in Project\u2026": functools.partial(
                self._quick.show, WORKSPACE_PREFIX
            ),
            "Go to Matching Bracket": lambda: self._at_caret(lambda document, _line: document.go_to_bracket()),
            "Go to Line\u2026": functools.partial(self._quick.show, LINE_PREFIX),
            "Next Problem": functools.partial(self._marks.step_problem, True),
            "Previous Problem": functools.partial(self._marks.step_problem, False),
            "Back": self._going.go_back,
            "Forward": self._going.go_forward,
            "Show in symbol graph": self._show_in_symbol_graph,
            "Module map": self._show_module_map_here,
            "Show Assembly": self._assembly.show,
            "Show Structure Layout": self._layouts.toggle,
            "Show in the PDF": self._papers.show_line,
            "Copy GitHub Link": self._copy_github_link,
            "Show in Waves": self._show_in_waves,
            "Show in Block Diagram": self._show_in_blocks,
            "Show on the Chip": self._show_on_chip,
            "Show diagram": self._show_diagram_here,
            "History of this file": lambda: self._show_history(self._path),
            "History of these lines": self._show_lines_history,
            ASK: self._ask_about_selection,
        }.get(label)
        if action is not None:
            action()

    def _show_lines_history(self) -> None:
        """Of the selection, or of the caret's line."""
        document = self._current_document()
        if document is not None and self._path not in self._library:
            self._show_history(self._path, selected_lines(document.selection), document.text)

    def _ask_about_selection(self) -> None:
        """Whole lines; the caret's when nothing is selected."""
        document = self._current_document()
        if document is None or self.core.agents is None:
            return
        first, last = selected_lines(document.selection)
        text = "\n".join(document.text.split("\n")[first - 1 : last])
        self._agents.start_for(selection_task(self._path, first, last, text), "folder", may_continue=True)

    def _show_history(self, path: str | None, lines: tuple[int, int] | None = None, text: str = "") -> None:
        if self._git.git is None and path and not lines and self._kept.there:
            self._kept.show(path)
        elif self._git.git is None:
            self.status.value = "This project has no git history, or is not trusted"
        elif path:
            self._git.log.show(path, lines, text)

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
        if not self._post(lambda: answer.set_result(self._current_line()), owed=True):
            return None
        return answer.result(timeout=30)

    def _current_line(self) -> tuple[str, int] | None:
        if self._path is None:
            return None
        return self._path, self._documents[self._path].caret[0]

    def _show_breakpoints(self, path: str) -> None:
        document = self._documents.get(path)
        if document is not None:
            breakpoint_marks.show(document, path, self.core.breakpoints, self.core.bookmarks)

    def _select(self, path: str, text: str, span) -> None:
        start, end = byte_position(text, span.start), byte_position(text, span.end)
        # selected, it would be Neovim's visual mode
        self._documents[path].jump_to(*start, end=start if self._neovim.is_on else end)

    def _here(self):
        """The caret's place, in a read-only library file and in a notebook's cell too: where Back leads."""
        document = self._documents.get(self._path) if self._path in self._library else None
        if document is not None:
            return location_at(self._path, document.text, *document.caret)
        return self._caret_location() or self._notebooks.place_in_code()

    def close(self, *, leave: bool = False) -> None:
        """Ends the window, and the core with it; `leave` keeps the core for a next window."""
        if self._closed:
            return
        self.core.settled.set()
        try:
            for unsubscribe in self._unsubscribers:
                unsubscribe()
            self._debug.close()
            self._page_pictures.stop()
            self._rst_pages.stop()
            self._looks.stop()
            self._spelling.close()
            self._suggestions.close()
            self._papers.close()
            if self._symbols is not None:
                self._symbols.close()
            if self._diagram_tabs is not None:
                self._diagram_tabs.close()
            for last in (self._kept_edits.stop, self._kept_layout.save_layout, self._folded.stop):
                try:
                    last()
                except Exception:
                    _LOGGER.exception("cannot save the layout, or what is folded")
        finally:
            self._leave_core()
            if leave:
                self.core.run_each(("run.stop", "debug.stop"))  # builds and tests go on
                self._runner.shutdown(wait=False)  # what was asked is still done, a build as well
            else:
                self.core.stop_work()
                # A running command still uses the core: it ends first; queued ones never start.
                self._runner.shutdown(wait=True, cancel_futures=True)
            # not waited for: a pip run can take minutes, and closing must not wait for it
            self._installer.shutdown(wait=False, cancel_futures=True)
            self._quick.close()
            self._moves.outside.close()
            self._search.close()
            if leave:  # a cell that waits for a build ends with it
                threading.Thread(target=self._consoles.close, name="candide-console-end").start()
            else:
                self._consoles.close()
            self._neovim.close()
            self._image_offer.close()
            self._terminals.close()
            self._herdr.close()
            self._notebooks.close()
            self._scripts.close()
            self._http.close()
            self._file_pages.close()
            self._comparison.close()
            self._trends.stop()
            self._waves.stop()
            self._blocks.diagram.leave()
            self._chip.leave()
            self._modules.map.close()
            self._assembly.close()
            if self._tests is not None:
                self._tests.close()
            self._git.stop()
            self._versions.stop()
            if self._github is not None:
                self._github.stop()
            if self._pulls is not None:
                self._pulls.stop()
            self._agents.stop()
            self._news.close()
            if self._monitor is not None:
                self._monitor.close()
            self._board.close()
            self._failures.close()
            self._outline.close()
            self._setup.close()
            if self._python is not None:
                self._python.close()
            self._new_project.stop()
            if leave:
                self._forget_documents()
            else:
                self.core.close()

    def _forget_documents(self) -> None:
        """The next window reads the files again: edits not saved went with this one."""
        for path in self._documents:
            self.core.documents.close(path)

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
            open_at=lambda target: self._going.jump_to(self._here(), target, ""),
            say=lambda message: setattr(self.status, "value", message),
            show_list=self._show_symbol_list,
            more=self.symbol_more_source,
            reveal=self._reveal_symbol_graph,
        )
        self.symbol_more.observe_activate(self._symbols.more_chosen)
        self._symbol_hint = hints.Hint(hints.SYMBOLS)
        self._symbol_menu = self._diagram_menu(lambda: self.symbol_diagram, "symbol graph")
        self.core.panels.add(
            "symbol_graph", "Symbol graph", self._build_symbol_graph, area="bottom", icon=panel_icons.SYMBOLS
        )

    def _setup_diagram_tabs(self) -> None:
        plugin = self.core.diagrams
        if plugin is None:
            return
        self._diagram_tabs = DiagramTabs(
            plugin,
            post=self._post,
            open_tab=self._open_tool_tab,
            open_at=lambda target: self._going.jump_to(self._here(), target, ""),
            new_document=self.new_document,
            menu_for=self._diagram_menu,
            retitle=self._retitle,
            light=is_light(self.core.settings.current),
        )
        self._post(self._diagram_tabs.show_known)

    def _diagram_menu(self, diagram_of, title: str, acts=None) -> ExportMenu:
        return ExportMenu(diagram_of, title, self.core.workspace.root, lambda text: self._post(lambda: setattr(self.status, "value", text)), acts)

    def _open_tool_tab(self, key: str) -> None:
        if key in self.open_files.to_list():
            self.current_file.value = key
        else:
            self.open_files.push(key)

    def _step_change(self, forward: bool) -> None:
        if is_pull_key(self.current_file.value):
            self._pulls.step(forward)
        elif self._git.has_steps(self.current_file.value):
            self._git.step(forward)
        else:
            self._review.step(forward)

    def _move_talk(self) -> None:
        if self._pulls is not None:
            self._pulls.move_talk()
        else:
            self.status.value = "Not in a git repository you trust"

    def _step_talk(self, forward: bool) -> None:
        if self._pulls is not None:
            self._pulls.step_talk(forward)
        else:
            self.status.value = "Not in a git repository you trust"

    def _next_review_file(self) -> None:
        if self._pulls is not None:
            self._pulls.next_file()
        else:
            self.status.value = "Not in a git repository you trust"

    def _review_own(self, what: str) -> None:
        if self._pulls is not None:
            self._pulls.start(what)
        else:
            self.status.value = "Not in a git repository you trust"

    def _of_git(self, act) -> None:
        if self._git.git is not None:
            act(self._git)
        else:
            self.status.value = "Not in a git repository you trust"

    def _reveal_symbol_graph(self) -> None:
        self._symbol_hint.show(False)
        self._reveal_panel("symbol_graph")

    def _reveal_panel(self, name: str) -> None:
        """Brings panel `name` to the front: reopens it if closed, opens it over the dock if it
        sits on a side bar, else shows its tab. One the user asks for is not one a program slid out."""
        self._slid_over = ""
        self.let_in_panel(name)
        if name in self.layout.closed:
            self._reopen_panel(name)
        if any(entry["name"] == name for entry in self.layout.auto_hidden):
            self.layout.auto_open = name
            return
        self._raise_panel(name)

    def _slide_back(self) -> None:
        """The panel a program's output unfolded over the files, if the user did not unfold it: it goes back,
        the file being what one looks at when the program stops."""
        if self._slid_over and self.layout.auto_open == self._slid_over:
            self.layout.auto_open = ""
        self._slid_over = ""

    def _reopen_panel(self, name: str) -> None:
        closed = [other for other in self.layout.closed if other != name]
        layout, folded = self.core.panels.placed(
            self.layout.value, self.layout.auto_hidden, {*closed, *self.layout.floating}
        )
        self.layout.closed = closed
        self.layout.value = layout
        self.layout.auto_hidden = folded

    def _show_trends(self) -> None:
        self._open_tool_tab(TRENDS_KEY)
        self._trends.start()

    def _toggle_panel(self) -> None:
        """The one folded out over the files; the keyboard returns to the text as it goes."""
        self._last_panel, self.layout.auto_open = self.layout.auto_open or self._last_panel, "" if self.layout.auto_open else self._last_panel
        if not self.layout.auto_open and self._path in self._documents:
            self._documents[self._path].focus()

    def _move_tab(self, name: str) -> None:
        layout = across(self.layout.value, name, self.open_files.to_list())
        if layout is None:
            self.status.value = "Open another file first: the two then show side by side"
        else:
            self.layout.value = layout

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
        self._modules.show(folder)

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
            diagram = plugin.key_of(path, index)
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
                self._symbol_hint.build(vb),
                vb.diagram(self.symbol_diagram),
                vb.context_menu(self._symbol_menu.menu),
                vb.visible_if(
                    self.symbol_list_shown,
                    lambda: fitted_tree(vb, self.symbol_more, _MOST_MORE_SYMBOLS, detail=False, filter=True),
                ),
            )
        )

    def rendered(self, path: str):
        """The rendered page shown beside `path`'s editor."""
        return self._rendered[path]

    def _render(self, path: str) -> None:
        if path not in self._rendered:
            return
        if is_rst(path):
            self._rst_pages.show(path)
        else:
            self.show_page(path, as_github(self._documents[path].text, self.core.workspace.files))

    def show_page(self, path: str, markdown: str) -> None:
        """What the page beside `path`'s editor says."""
        self._rendered[path].set_text(with_drawings(markdown), markdown=True)
        self._page_pictures.show(path, self._rendered[path])

    def _build_folder_changed(self) -> None:
        self._meson.refresh()
        self._unbuilt.build_changed()
        self._start.project.refresh()

    def _build_chosen(self, label: str) -> None:
        asked = {**_BUILD_COMMANDS, "New Build Folder\u2026": "setup"}.get(label)
        if asked and self._meson.command(asked) not in {info.name for info in self.core.commands.list()}:
            self.status.value = NOTHING_TO_BUILD
            return
        if label in _NEED_FOLDER and not self._meson.has_folder(lambda: self._build_chosen(label)):
            return
        if label in _BUILD_COMMANDS:
            self._run_command(self._meson.command(_BUILD_COMMANDS[label]), worker=self.core.builder)
        elif label == "Check the Code":
            self._check.choose()
        elif label == "Load into the Board":
            self._board.load()
        elif label == "Write to Flash\u2026":
            self._board.write_flash()
        elif label == "Cancel":
            self._cancel_builds()
        elif label == "Build Target\u2026":
            model = self._meson.model()
            names = [target.name for target in model.targets] if model else []
            self._choose(
                names,
                lambda name: self._run_command(
                    self._meson.command("build_target"), worker=self.core.builder, target=name
                ),
                "Build which target?",
                NO_TARGETS,
            )
        elif label == "Run Test\u2026":
            model = self._meson.model()
            names = [test.name for test in model.tests] if model else []
            self._choose(
                names,
                lambda name: self._run_command(
                    self._meson.command("test_one"), worker=self.core.builder, name=name
                ),
                "Run which test?",
                "The project has no test",
            )
        elif label == "New Build Folder\u2026":
            self._meson.show_setup()
        elif label == "Install\u2026":
            self._meson.install()
        elif label == "Delete a Build Folder\u2026":
            self._meson.delete_folder()
        elif label == "Compare Build Folders\u2026":
            self._meson.compare_folders()
        elif label == "Terminal With Its Environment":
            self._meson.open_terminal()
        elif label == "Preset\u2026":
            self._meson.choose_preset()
        elif label in _FOLDER_CHOICES:
            self._choose(
                self._meson.call("folders") or [],
                lambda name: self._run_command(self._meson.command("select"), name=name),
                _FOLDER_CHOICES[label],
            )
        elif label == "Board\u2026":
            self._arduino.choose_board()
        elif label == "Build for a Board\u2026":
            self._board.choose_board()
        elif label == "Arduino Library\u2026":
            self._arduino.choose_library()
        elif label == "Arduino Examples\u2026":
            self._arduino.choose_example()
        elif label == "Sketch\u2026":
            self._arduino.choose_sketch()

    def _cells_chosen(self, label: str) -> None:
        if label == "Save as a Notebook":
            cell_exports.save_script(self)
        elif label == "Save as a Python Script":
            cell_exports.save_notebook(self)
        elif self._notebooks.shown() is not None:
            self._notebooks.act(label)
        else:
            self._scripts.act(label)

    def _run_chosen(self, label: str) -> None:
        action = {
            "Run File": self._runs.file,
            "Run Target\u2026": self._runs.choose_target,
            "Run Options\u2026": self._runs.show,
            "My Commands\u2026": self._own_commands.choose,
            "Profile File": self._profile.profile_file,
            "Profile Target\u2026": self._profile.choose_target,
            "Profile Compile Time": self._profile.compile_time,
            "What Fills a Program\u2026": self._profile.choose_sizes,
            "Stack of a Program\u2026": self._profile.choose_stack,
            "Time It\u2026": self._timing.choose,
            "Show Its Window\u2026": self._window_tab.choose,
            "Simulate": self._waves.simulate,
            "Find Memory Errors\u2026": self._watched_runs.choose,
            "Prove Assertions": self._waves.prove,
            "New Test Bench": self._waves.new_bench,
            "Run Selected Lines": lambda: self._scripts.act(label),
            "Run Again": self._runs.again,
            **{label: functools.partial(self._on_tests, act) for label, act in _TEST_ITEMS.items()},
            "Python Environment\u2026": lambda: self._python.show(),
            "Stop": lambda: self._run_command("window.stop", worker=self.core.builder),
        }.get(label)
        if action is not None:
            action()

    def _on_tests(self, act) -> None:
        if self._tests is None:
            self.status.value = NO_TESTS
        else:
            act(self._tests)

    def _runnable(self) -> list[str]:
        model = self._meson.model()
        made = [target.name for target in model.targets if target.runs] if model else []
        return [*made, *(script.name for script in self.core.scripts_beside())]

    def _executables(self) -> list[str]:
        model = self._meson.model()
        return [target.name for target in model.targets if target.type == "executable"] if model else []

    def _edit_chosen(self, label: str) -> None:
        action = {
            "Undo": lambda: self._step_history("undo"),
            "Redo": lambda: self._step_history("redo"),
            "Find": lambda: self._find("open_find"),
            "Replace": lambda: self._find("open_find", replace=True),
            "Find Next": lambda: self._find("find_step", 1),
            "Find Previous": lambda: self._find("find_step", -1),
            **{label: functools.partial(self._changing.edit_lines, what) for label, what in _LINE_EDITS.items()},
            **{act: functools.partial(self._changing.change_text, act) for act in text_edits.ACTS},
            **{label: functools.partial(self._add_carets, where) for label, where in _MORE_CARETS.items()},
            "Expand Selection": self._grow.expand,
            "Shrink Selection": self._grow.shrink,
            "Select to Matching Bracket": lambda: self._at_caret(lambda document, _line: document.go_to_bracket(select=True)),
            "Undo File Changes": self._changes.undo,
            "Format Document": self._changing.format_document,
            "Format Selection": functools.partial(self._changing.format_document, selection=True),
            "Organize Imports": self._tidy_code.organize_imports,
            "Quick Fix\u2026": self._changing.quick_fix,
            **{label: functools.partial(self._extract.act, label) for label in ("Extract Variable", "Extract Function", "Inline Variable")},
            "Insert Snippet\u2026": self._snippets.choose,
            describe_side.LABEL: self._describe.act,
            "Show What the Call Takes": self._say_call,
            "Fold": lambda: self._at_caret(lambda document, line: document.close_section(line)),
            "Unfold": lambda: self._at_caret(lambda document, line: document.open_section(line)),
            "Fold All": lambda: self._at_caret(lambda document, _line: document.close_sections()),
            "Unfold All": lambda: self._at_caret(lambda document, _line: document.open_sections()),
        }.get(label)
        if action is not None:
            action()

    def _copy_github_link(self) -> None:
        """To the selected lines, or the caret's."""
        document, path = self._current_document(), self._path
        if document is None or path in self._library or self._github is None:
            return
        text, lines = document.text, selected_lines(document.selection)
        self._git.read(lambda git: self._git.github.lines_link(git, path, text, lines), self._github_link_found)

    def _github_link_found(self, done) -> None:
        try:
            link = done.result()
        except (ValueError, RuntimeError, OSError) as error:
            self.status.value = str(error)
            return
        copy_text(link)
        self.status.value = f"Copied {link}"

    def _add_carets(self, where: str) -> None:
        self._at_caret(lambda document, _line: document.add_carets(where))

    def _set_typing(self, path: str) -> None:
        settings = self.core.settings.current
        follow_settings(self._documents[path], settings, wraps(path, "prose"))
        self._documents[path].set_wrap(self._wrapped.get(path, wraps(path, settings.wrap)))
        language = self.core.languages.for_path(path)
        self._documents[path].set_completes_after(opens_after(path) or (language.members if language is not None else []))
        self._set_indent(path)

    def _toggle_wrap(self) -> None:
        """For the file shown, while Candide is open."""
        path = self._path
        if path in self._documents:
            self._wrapped[path] = not self._documents[path].wrap
            self._documents[path].set_wrap(self._wrapped[path])
            self._menu_bar.refresh()

    def _set_typing_everywhere(self) -> None:
        for path in self._indents.keys() & self._documents.keys():
            self._set_typing(path)

    def _set_indent(self, path: str) -> None:
        document = self._documents[path]
        indent = indent_of(self.core.workspace.root, path, document.text, self.core.settings.current.tab_size)
        document.set_indent(indent.width, tabs=indent.tabs)
        self._indents[path] = indent

    def _find(self, method: str, *args, **keywords) -> None:
        document = self._current_document()
        if document is not None:
            getattr(document, method)(*args, **keywords)

    def _step_history(self, step: str) -> None:
        if self._neovim.step_history(step):
            return
        document = self._current_document()
        if document is not None and not getattr(document, step)():
            self.status.value = f"Nothing to {step}"

    def _selected_location(self):
        """The selection, or the caret: what can be extracted to a function depends on it."""
        here = self._caret_location()
        if here is None:
            return None
        start, end = (location_at(here.path, self._open_text(here.path), *at) for at in self._documents[here.path].selection)
        return Location(here.path, Range(start.range.start, end.range.end))

    def _show_manual_page(self) -> None:
        if name := self._renaming.word_at_caret():
            self._file_pages.open_manual(name)
        else:
            self.status.value = "Put the caret on the name of a function first"

    def _at_caret(self, act) -> None:
        document = self._current_document()
        if document is not None:
            act(document, document.caret[0])

    def _show_in_waves(self) -> None:
        self._waves.show_named(list(filter(None, [self._renaming.word_at_caret()])))

    def _show_in_blocks(self) -> None:
        if (here := self._caret_location()) is not None:
            self._blocks.show_code(here.path, here.range.start.line)

    def _show_on_chip(self) -> None:
        if (here := self._caret_location()) is not None:
            self._chip.show_code(here.path, here.range.start.line)

    def _tab_menu(self, name: str) -> list[str]:
        return tab_items(name, self.open_files.to_list(), kept=self._kept.is_shown(name))

    def _tab_menu_chosen(self, name: str, label: str) -> None:
        action = {
            "Close saved": self._close_saved,
            "Close all": self._tabs.close_all,
            "Reopen closed tab": self._tabs.reopen,
            "Move to the other side": lambda: self._move_tab(name),
            TAKE_BACK: lambda: self._kept.take_back_shown(name),
            "Discard edits": lambda: self._review.discard(name),
            "Copy path": lambda: copy_text(str(self.core.workspace.root / name)),
            "Copy relative path": lambda: copy_text(name),
            "Show in Files": lambda: self._git._show_in_files(name),
        }.get(label)
        if action is not None:
            action()

    def _close_saved(self) -> None:
        names = self.open_files.to_list()
        for index in reversed(range(len(names))):
            if names[index] not in self._modified and not self._review.is_unsaved(names[index]):
                self.open_files.erase(index)

    def _editor_menu_items(self) -> list[str]:
        language = self.core.languages.for_path(self._path) if self._path else None
        return editor_items(
            markdown=self._path is not None and is_markdown(self._path), agents=self.core.agents is not None,
            cpp=language is not None and language.name == "cpp", waves=self._waves.waves is not None,
            blocks=self.core.hdl_design is not None and self._path is not None and is_source(self._path),
            chip=self.core.chip is not None and self.core.board.now is not None and self._path is not None and is_source(self._path),
            github=self._github is not None and self._path not in self._library,
            latex=self._path is not None and self._path not in self._library and self._papers.takes(self._path),
            paused=self._debug.is_paused_in(self._path), memory=self.core.debugger.has_memory, script=self._scripts.takes(self._path), cells=self._scripts.has_pieces,
            requests=self._http.takes(self._path),
            test=self._tests is not None and (here := self._caret_line()) is not None and self._tests.written_at(*here) is not None,
        )

    def _editor_menu_choice(self, label: str) -> None:
        self._go_chosen(label)
        self._edit_chosen(label)
        self._clipboard_chosen(label)
        if label in ("Debug Test at Cursor", "Show Value as Table", menus.SHOW_MEMORY, menus.STOP_ON_CHANGE):
            self._debug.chosen(label)
        elif label in _TEST_ITEMS or label == "Run Selected Lines":
            self._run_chosen(label)
        elif label == "Send Request":
            self._http.send_shown()
        elif label in ("Run Cell", "Debug Cell"):
            self._scripts.act(label)

    def _clipboard_chosen(self, label: str) -> None:
        if label == "Paste":
            prism.paste()
        elif label == "Compare With Clipboard":
            self._comparison.with_clipboard()
        elif label in ("Cut", "Copy"):
            self._copy_selection(cut=label == "Cut")

    def _copy_selection(self, cut: bool) -> None:
        document = self._current_document()
        if document is None:
            return
        start, end = document.selection
        if start == end:
            return
        copy_text(selected_text(document.text, (start, end)))
        if cut and self._path not in self._library:
            document.replace(start, end, "")

    def replace_and_save(self, path: str, text: str) -> None:
        """An agent's new text of an open file."""
        self._changing.replace_text(path, text.replace("\r\n", "\n"))
        self._write(path, by_user=False)

    def _cancel_builds(self) -> None:
        cancel = self._meson.command("cancel")
        if cancel in {info.name for info in self.core.commands.list()}:
            self.core.commands.run(cancel)

    def _choose(self, labels: list[str], act, title: str = "", none: str = "There is nothing to choose") -> None:
        """The quick-open popup, picking among `labels`; the chosen one goes to `act`. `title` says what is asked,
        `none` what the status bar says instead of an empty popup."""
        if labels:
            self._quick.choose([(label, functools.partial(act, label)) for label in labels], title)
        else:
            self.status.value = none

    def may_close(self) -> bool:
        """Logic thread: the user closes the window. False keeps it open, with a question."""
        return self._quitting.may_close()

    def goes_on(self, stop_project) -> None:
        """The project outlives this window: closing it says so, and offers `stop_project()` too."""
        self._quitting.goes_on(stop_project)

    def quit(self) -> None:
        """Logic thread: the window ends, whatever it would lose."""
        self.is_ending = True
        prism.quit()

    def may_stop(self) -> bool:
        """Any thread but the logic one: whether the project can stop with nothing lost. False shows the question.
        RuntimeError when the window is too busy to tell; it asks nothing later."""
        answer: concurrent.futures.Future = concurrent.futures.Future()

        def look() -> None:
            if answer.set_running_or_notify_cancel():
                answer.set_result(self._quitting.may_stop())

        if not self._post(look, owed=True):
            return True  # it is gone
        try:
            return answer.result(_STOP_SECONDS)
        except concurrent.futures.TimeoutError:
            if answer.cancel():
                raise RuntimeError("its window is busy, try again in a moment") from None
            return answer.result(_STOP_SECONDS)  # it looks just now

    def unsaved_files(self) -> list[str]:
        """Any thread."""
        return list(self._modified)  # copied in one step: no need to ask the window's thread, which may wait for the one that asks

    def reopen(self) -> bool:
        """Closes the window to open the folder again: agents, plugins and GitHub start with the
        folder. False, and nothing happens, when that would lose edits or end a program."""
        debugging = self.core.debugger.state.status not in ("idle", "ended")
        talking = self.core.agents is not None and any(not each.ended for each in self.core.agents.running())
        busy = talking or self._modified or self.core.output.running or debugging or self._consoles.kernel_started or self._terminals.busy or self._notebooks.busy or bool(self._scripts.running())
        if busy or not self.may_reopen:
            return False
        self.reopening = True
        self.quit()
        return True

    def offer_reopen(self, why: str = "This folder is trusted now: what was off starts when it opens again.") -> None:
        if self.may_reopen:
            self._offers.make(Offer("reopen", why, "Open again", lambda: self._reopen_or_say(why), "Later", kept=False))

    def _reopen_or_say(self, why: str) -> None:
        if not self.reopen():
            self.status.value = "Save your files and end what runs first"
            self.offer_reopen(why)

    def open_drawing(self, target: str, where: str) -> bool:
        """The diagram clicked in a page, in a tab of its own with zoom, checked against the code; `where` names the tab, or is the
        project's file that has it. False for any other link."""
        if not target.startswith(DIAGRAM):
            return False
        plugin = self.core.diagrams
        if plugin is None:
            self.status.value = "The diagrams plugin is not there"
            return True
        text = diagram_at(target)
        blocks = mermaid_blocks(self._documents[where].text) if where in self._documents else []
        index = next((at for at, block in enumerate(blocks) if block.text.rstrip("\n") == text), None)
        if index is not None:
            self._show_diagram_file(where, index)
        else:
            name = pathlib.PurePosixPath(where).name or "chat"
            self._runner.submit(plugin.show, text, f"{name} {parse(text).kind}")
        return True

    def _follow_in_page(self, page: str, target: str) -> None:
        if self.open_drawing(target, page):
            return

        def go_to(path: str, fragment: str) -> None:
            document = self._documents.get(path)
            if document is None:
                return
            line = line_of_fragment(self._rst_pages.text(path) if is_rst(path) else document.text, fragment)
            if line is None:
                self.status.value = f"no {fragment} in {path}"
            else:
                document.jump_to(line, 0)

        follow(target, page, self.core.workspace.root, open_file=self._open, go_to=go_to, say=lambda text: setattr(self.status, "value", text))

    def _open_link(self, target: str, said: str = "") -> None:
        """`said`: the text it was clicked in, which can tell how a compiler counts its columns."""
        place = _PLACE.match(target)
        if place is None:
            self.status.value = f"cannot open {target}"
            return
        path, line, column = place.groups()
        if self._refuse_other_computer(path):
            return
        self._open(path)
        document = self._documents.get(path)
        if document is not None:
            code = line_of(document.text, int(line))
            document.jump_to(int(line), utf16_to_byte(code, self._marks.column_of_message(path, int(line), int(column), code, said)))

    def _refuse_other_computer(self, path: str) -> bool:
        """True, saying so, for a path that a program said: asked for a file, that computer would be told who the user is."""
        if is_network_path(path):
            self.status.value = f"{path} is on another computer: not opened"
            return True
        return False

    def _build_files(self, vb):
        vb.vstack(
            lambda: (
                vb.tree(self.files, detail=False, filter=True),
                vb.context_menu(self.files_menu),
            )
        )

    def _panels(self) -> list[tuple]:
        """Of the dock. A key of the notebook in front does nothing while the keyboard is in one of them."""

        def without_its_keys(build):
            return lambda vb: vb.shortcuts(self._keys_of_the_notebook, lambda: build(vb))

        return [(name, title, without_its_keys(build), icon) for name, title, build, icon in self.core.panels.dock_panels()]

    def _keys_of_the_notebook(self) -> dict:
        if self._notebooks.shown() is None and not self._scripts.has_pieces:
            return {}
        return {key: lambda: None for item in menus.items() if item.needs in ("notebook", "cells") and (key := self._keys.get(item.id))}

    def _build_document(self, vb, path: str) -> None:
        build = {
            START_KEY: self._start.build,
            TRENDS_KEY: self._trends.build,
            MODULES_KEY: self._modules.build,
            ASSEMBLY_KEY: self._assembly.build,
            WAVES_KEY: self._waves.build,
            BLOCKS_KEY: self._blocks.build,
            CHIP_KEY: self._chip.build,
            PROFILE_KEY: self._profile.build,
            WINDOW_KEY: self._window_tab.build,
            TIMING_KEY: self._timing.build,
            TIMELINE_KEY: self._timeline.build,
        }.get(path)
        if build is not None:
            build(vb)
            return
        if is_page_key(path) or is_value_key(path):
            self._file_pages.build_tab(vb, path)
            return
        if is_diagram_key(path):
            self._diagram_tabs.build(vb, path)
            return
        if path in self._git.diffs:
            self._git.build_diff(vb, path)
            return
        if path in self._review.documents:
            self._review.build_tab(vb, path)
            return
        if is_github_key(path):
            self._github.build_tab(vb, path)
            return
        if is_pull_key(path):
            self._pulls.build_tab(vb, path)
            return
        if is_run_key(path):
            self._github.ci.build_tab(vb, path)
            return
        if is_release_key(path):
            self._github.releases.build_tab(vb, path)
            return
        if self._notebooks.has(path):
            self._notebooks.build_tab(vb, path)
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
        elif document is not None and self._papers.takes(path):
            vb.vstack(lambda: (self._papers.build(vb, path, document), vb.context_menu(self.editor_menu)))
        elif self._scripts.takes(path):
            vb.vstack(lambda: (self._scripts.build(vb, path, document), vb.context_menu(self.editor_menu)))
        elif self._http.takes(path):
            vb.vstack(lambda: (self._http.build(vb, path, document), vb.context_menu(self.editor_menu)))
        elif document is not None:
            vb.vstack(
                lambda: (vb.code_editor(document), vb.context_menu(self.editor_menu))
            )

    def let_in_panel(self, name: str) -> None:
        """The project has a use for it since the window opened."""
        if name in self.core.panels.held_back:
            self.core.panels.let_in(name)
            self._reopen_panel(name)
            self._menu_bar.refresh()

    def put_away_panel(self, name: str) -> None:
        """The project has no use for it any more."""
        layout = self.layout
        self.core.panels.leave_out(name)
        if name in layout.closed:
            return
        layout.value = without(layout.value, name)
        layout.auto_hidden = [entry for entry in layout.auto_hidden if entry["name"] != name]
        layout.floating = [other for other in layout.floating if other != name]
        layout.auto_open = "" if layout.auto_open == name else layout.auto_open
        layout.closed = [*layout.closed, name]

    def _reopen_files(self, paths: list[str]) -> None:
        """So that the saved layout comes back as it was."""
        files = set(self.core.workspace.files())
        for path in paths:
            if path in files:
                self._open(path, recent=False, focus=False)
                if path in self._saved_carets and path in self._documents:
                    self._documents[path].set_caret(*self._saved_carets[path])

    def _tab_title(self, key: str) -> str:
        if is_diagram_key(key) and self._diagram_tabs is not None:
            return self._diagram_tabs.title(key)
        return title_of_tab(key, self._library)

    def _retitle(self, key: str) -> None:
        """The dock asks for the titles again when its list changes."""
        names = self.open_files.to_list()
        if key in names:
            self.open_files.set(names.index(key), key)

    def _tab_tooltip(self, key: str) -> str:
        if key in TOOL_TITLES:
            return TOOL_TITLES[key]
        if is_dynamic_key(key):
            return key
        return str(self.core.workspace.root / key)

    def _open(self, path: str, *, recent: bool = True, focus: bool = True) -> None:
        """`focus`: the user asked for it, so the keyboard goes to its text."""
        if self._library_files.is_library(path):
            self._library_files.open_library(path)
            if focus and path in self._documents:
                self._documents[path].focus()
            return
        if self._notebooks.takes(path):
            self._note_recent(self._notebooks.open(path, focus), recent)
            return
        was_open = self.core.documents.get(path) is not None
        try:
            document = self.core.documents.open(path)
        except FileNotFoundError:
            self.status.value = f"{path} is gone"
            return
        except NotTextError:
            if self._file_pages.takes(path):
                self._file_pages.open(path)
                self._note_recent(path, recent)
                return
            self.status.value = f"{path} is not a text file"
            return
        except OSError as error:
            self.status.value = f"cannot read {path}: {error.strerror}"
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
            self._scripts.read(key)
            self._http.read(key)
            self.open_files.push(key)  # the dock gives it a panel and makes it current
        self._open_paths.add(key)
        if focus:
            source.focus()
        if key.lower().endswith(".mmd"):
            self._show_diagram_file(key)
        self._note_recent(key, recent)
        self._path = key
        self._outline.shown(key)
        self._refresh_status()
        self._marks.refresh_problems()

    def _see(self, path: str) -> None:
        """Opened to be looked at: a table as one, not as its text, unless that is open already."""
        if self._profile.takes(path):
            self._profile.open_file(path)
        elif self._waves.takes(path) and path not in self.open_files.to_list():
            self._waves.open_file(path)
            self._note_recent(path, True)
        elif self._file_pages.takes(path) and path not in self.open_files.to_list() and not self._file_pages.is_text(path):
            self._file_pages.open(path)
            self._note_recent(path, True)
        else:
            self._open(path)

    def _note_recent(self, path: str, recent: bool) -> None:
        if recent:
            self._recent_files.add(path)
            self._show_recent()

    def _new_document(self, path: str, text: str, library: bool = False):
        source = self.new_document(text)
        source.set_language(highlight_of(self.core, path))
        source.set_sections_by_indent()
        source.kept_heads = self._kept_heads(path)
        name = self._names[path] = OpenName(path)
        if not library:
            self._folded.opened(source, name)
        breakpoint_marks.attach(source, name, self.core.breakpoints, self.core.bookmarks)
        self._documents[path] = source
        self._neovim.attach(path)
        source.observe_caret(lambda _at: self._caret_moved(name.path))
        if not library:
            self._set_typing(path)
            self._wire_project_document(source, name)
            self._show_project_file(path)
            self._scripts.read(path)
            self._http.read(path)
            self._profile.lines.look(path)
        return source

    def _wire_project_document(self, source, name: OpenName) -> None:
        source.observe(lambda *_: self._edited(name.path))
        source.set_hover(lambda block, byte: self._hover(name.path, block, byte), markdown=True)
        source.set_gutter_hover(lambda block: self._gutter_hover(name.path, block), markdown=True)
        source.observe_follow(lambda at: self._post(lambda: self._going.followed(name.path, at)))
        source.set_completer(lambda block, byte: self._offered(name.path, block, byte))
        source.observe_completing(lambda item: self._completed(name.path, item))
        source.set_completion_about(lambda item: self._lsp.about(name.path, source, item), markdown=True)
        source.set_margin_click(lambda block: self._margin_clicked(name.path, block))
        source.set_paste_image(lambda mime, data: self._picture_pasted(name.path, mime, data))

    def _margin_clicked(self, path: str, block: int) -> None:
        if self._profile.lines.has(path):
            self._profile.show_line(path, block)
        elif self._git.repository:
            self._git.authors.clicked(path, block)

    def _picture_pasted(self, path: str, mime: str, data: bytes) -> None:
        if not pasted_pictures.takes(path):
            self.status.value = "A picture can be pasted in a Markdown, reStructuredText or LaTeX file"
            return
        document = self._documents[path]
        try:
            kept, snippet = pasted_pictures.keep(self.core.workspace.root, path, document.text, mime, data)
        except (OSError, ValueError) as error:
            self.status.value = f"The picture is not kept: {error}"
            return
        document.insert_snippet(snippet)
        self.status.value = f"Saved as {kept}"

    def _offered(self, path: str, block: int, byte: int) -> list[tuple]:
        document = self._documents[path]
        told = self._lsp.completions(path, document, block, byte)
        if not told and (names := self._own_names.at(path, block, byte)):
            return names
        known = [*self._snippets.offered(self._snippets.language_of(path), document, block, byte), *told]
        return self._scripts.with_kernel_names(path, known, block, byte)

    def _completed(self, path: str, item: tuple) -> None:
        self._imports.taken(path, item, lambda: self._documents[path].text, lambda edits: self._changing.apply_edits(path, edits))

    def document_renamed(self, old: str, new: str) -> None:
        """The document stays, with its caret, its unsaved edits and what can be undone."""
        source = self._documents[new] = self._documents.pop(old)
        name = self._names[new] = self._names.pop(old)
        name.path = new
        self._rendered.pop(old, None)
        self._indents.pop(old, None)
        if old in self._wrapped:
            self._wrapped[new] = self._wrapped.pop(old)
        if old in self._modified:
            self._modified.remove(old)
            self._modified.add(new)
        self._neovim.renamed(new)
        self._edited_places.renamed(old, new)
        source.set_language(highlight_of(self.core, new))
        self._set_typing(new)
        self._show_project_file(new)

    def _show_project_file(self, path: str) -> None:
        """What is shown with a document because of its name."""
        if prism.has_markdown and (is_markdown(path) or is_rst(path)):
            self._rendered[path] = self.new_document("")
            self._rendered[path].set_link_click(functools.partial(self._follow_in_page, path))
            self._render(path)
        self._marks.refresh_marks(path)
        self._git.opened(path)
        self._versions.opened(path)

    def _hover(self, name: str, block: int, byte: int) -> str | None:
        document = self._documents[name]
        column = byte_to_utf16(line_of(document.text, block), byte)
        warnings = diagnostic_rows(self.core.facts.of(name, "diagnostic"))
        server = self._lsp.hover(name, document, block, byte)
        text = hover_text(warnings, block, column, server)
        value = self._debug.value_hover(name, document, block, byte)
        return text if value is None else "\n\n---\n\n".join(filter(None, (value, text)))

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
            self._see(path)

    def _current_changed(self, path: str) -> None:
        self._path = path if path in self._documents else None  # a diff tab is no file
        self._place.left()
        self._menu_bar.refresh()
        self._refresh_status()
        self._said = self._said if self._said is not None and self._said[0] == path else None
        if self._said is not None:
            self.status.value = self._said[1]
        self._marks.refresh_problems()
        self._neovim.show(self._path)
        self._show_caret(self._path)
        self._look_again(self._path, after=0.0)
        self._git.shown(self._path)
        self._outline.shown(self._path)
        self._unbuilt.look()
        self._reveal_file(path if self._notebooks.has(path) else self._path)
        self._file_pages.chosen(path)
        self._memory.shown(path)
        if is_diagram_key(path) and self._diagram_tabs is not None:
            self._diagram_tabs.focused(path)

    def _look_again(self, path: str | None, after: float | None = None) -> None:
        """What the language server knows of the file's text may have changed."""
        if path in self._documents and path not in self._library:
            if not self._http.takes(path):  # its colours are Candide's own
                self._looks.look(path, self._documents[path], self.core.settings.current.code_hints, after)
            self._spelling.look(path)
            self._workflow_offer.look(path)
            self._names_offer.look(path)

    def _kept_heads(self, path: str) -> int:
        """Not in prose, whose indented lists are no functions, nor with Neovim's keys: Neovim puts the caret on the lines they
        would cover."""
        settings = self.core.settings.current
        return _MOST_HEADERS if settings.kept_headers and not settings.neovim and not wraps(path, "prose") else 0

    def switch(self, setting: str) -> None:
        self.core.settings.set(setting, not getattr(self.core.settings.current, setting))

    def _reveal_file(self, path: str | None) -> None:
        """The tree shows the file being edited."""
        node = self.tree_source.id_of(path) if path is not None and path not in self._library else None
        if node is not None and node != self.files.selected:
            self.files.reveal(node)

    def _tab_removed(self, _index: int) -> None:
        self._neovim.tabs_closed()
        names = set(self.open_files.to_list())
        diffs = self._git.diffs
        for key in [key for key in diffs if key not in names]:
            del diffs[key]
        names -= diffs.keys()
        names = self._review.tabs_closed(names)
        if self._github is not None:
            names = self._github.tabs_closed(names)
        if self._pulls is not None:
            names = self._pulls.tabs_closed(names)
        if MODULES_KEY not in names:
            self._modules.map.leave()
        if BLOCKS_KEY not in names:
            self._blocks.diagram.leave()
        if CHIP_KEY not in names:
            self._chip.leave()
        names = self._notebooks.tabs_closed(names)
        names = self._file_pages.tabs_closed(names)
        if ASSEMBLY_KEY not in names:
            self._assembly.leave()
        if PROFILE_KEY not in names:
            self._profile.lines.leave()
        names = self._without_diagram_tabs(names) - TOOL_TITLES.keys()
        for key in self._library - names:
            self._library.discard(key)
            del self._documents[key], self._names[key]
        gone = self._open_paths - names
        self._open_paths = names
        for path in gone & self._documents.keys():
            self._documents[path].close_find()
            self._looks.forget(path)
            self._spelling.forget(path)
            self._workflow_offer.forget(path)
            self._papers.closed(path)
            self._rst_pages.closed(path)
            self._scripts.closed(path)
            self._http.closed(path)
        self._tabs.closed(gone & self._documents.keys())
        self._profile.lines.closed(gone)
        self._layouts.closed(gone)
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
        self._neovim.edited(path)
        self._git.edited(path)
        self._versions.edited(path)
        self._outline.edited(path)
        self._scripts.edited(path)
        self._http.edited(path)
        self._layouts.edited(path)
        self._look_again(path)
        self._suggestions.edited(path)
        # simplify: rendered on each change; cmark parses a README in well under a
        # millisecond. Debounce if a long document makes typing lag.
        self._render(path)
        if path == self._reloading:
            return
        document = self._documents[path]
        self.core.documents.change(path, document.text)
        self._post(functools.partial(self._going.note_edit, path))  # the caret moves once the edit is told
        self._modified.add(path)
        if path == self._path:
            self._refresh_status()

    def _save(self) -> None:
        if self._review.save(self.current_file.value) or self._notebooks.save(self.current_file.value):
            return
        if self._path is None or self._path in self._library:
            return
        self._save_file(self._path)
        self._tests_after_save([self._path])

    def _tests_after_save(self, paths: list[str]) -> None:
        if self._tests is not None:
            self._tests.saved(paths)

    def _save_file(self, path: str) -> None:
        if self._notebooks.has(path):
            self._write(path)
            return
        self._tidy(path)
        self._write(path)
        self._tidy_code.saved(path)

    def _tidy(self, path: str) -> None:
        edits = tidied(path, self._documents[path].text, editorconfig(self.core.workspace.root, path))
        if edits:
            self._changing.apply_edits(path, edits)

    def _write(self, path: str, by_user: bool = True) -> None:
        if self._notebooks.has(path):
            self._notebooks.write(path)
            return
        save_text(self.core.workspace.root / path, self._documents[path].text)
        self._bookmarks.saved(path)
        self._versions.refresh()
        if by_user:
            self._kept.saved(path)
            self._window_tab.saved(path)
        self._modified.discard(path)
        self._refresh_status()

    def welcome(self) -> None:
        """Candide's first start on this computer, straight into a project."""
        text = "First time here? Choose the look, and the keys of the editor you know."
        self._offers.make(Offer("welcome", text, "Choose\u2026", self._settings.show, "No, thanks"))

    def _theme_changed(self, name: str) -> None:
        """The system's own look may change while it is followed."""
        self._set_light(name == "light")

    def _set_light(self, light: bool) -> None:
        if self._diagram_tabs is not None:
            self._diagram_tabs.set_light(light)
        if light != self.light:
            self.light = light
            self._page_pictures.draw_again()
            self._notebooks.draw_again()
            self._scripts.draw_again()
            self._agents.set_light(light)
            self._chip.draw_again()

    def _settings_changed(self, settings) -> None:
        self._post(functools.partial(self._apply_settings, settings))

    def _apply_settings(self, settings) -> None:
        apply_look(settings)
        self._code_font.show(settings.font)
        self._set_light(is_light(settings))
        self._set_typing_everywhere()
        for path, document in self._documents.items():
            document.kept_heads = self._kept_heads(path)
        self._spelling.wanted()
        self._suggestions.settings_changed(settings)
        for path in self._open_paths:
            self._look_again(path, after=0.0)
        self._notebooks.settings_changed()
        self._neovim.apply(settings)
        self._git.settings_changed()
        self._menu_bar.refresh()
        keys, _problems = keys_of(settings)
        if keys != self._keys:
            self._keys = keys
            self._menu_bar.set_keys(keys)
            self._start.set_keys(keys)
            self._debug.set_keys(keys)
            self._terminals.keys_changed()

    def _workspace_changed(self, paths) -> None:
        self.tree_events.send(1)
        self._moves.outside.disk_changed(paths)
        self._post(lambda: self._reload_changed(paths))

    def _reload_changed(self, paths) -> None:
        """An open file changed on disk (an agent's edit) shows its new text, unless it has
        edits of its own."""
        paths = set(paths)
        self._page_pictures.files_changed(paths)
        self._notebooks.files_changed(paths)
        self._file_pages.files_changed(paths)
        self._meson.files_changed(paths)
        self._wraps.files_changed(paths)
        self._http.files_changed(paths)
        self._waves.files_changed(paths)
        shown = {path: document.text for path, document in self._documents.items()}
        keep = self._modified | self._library
        for path, text in changed_texts(self.core.workspace.root, paths, shown, keep).items():
            self._reload(path, text)
            if self.core.documents.get(path) is not None:
                self.core.documents.change(path, text)
        if any(pathlib.PurePosixPath(path).name == ".editorconfig" for path in paths):
            self._set_typing_everywhere()

    def _apply_workspace_change(self) -> None:
        self.tree_source.set_files(self.core.workspace.files(), self.core.workspace.folders())
        self.files.refresh()
        self._files.listed()
        self._menu_bar.files_changed()
        self._fitting.look()
        self._project_tools.files_changed()
        self._start.project.refresh()
        self._git.refresh()
        self._versions.refresh()

    def _server_status(self, message: str) -> None:
        self.status_events.send(message)

    def _apply_status(self, message: str) -> None:
        """News, that goes by itself: what is still wrong is in Set Up Tools."""
        self.server.value = message
        self._news_leaves.cancel()
        self._news_leaves = threading.Timer(NEWS_SECONDS, lambda: self._post(lambda: self._clear_server(message)))
        self._news_leaves.daemon = True
        self._news_leaves.start()

    def _clear_server(self, message: str) -> None:
        """Of the news that said it: one that came since stays."""
        if self.server.value == message:
            self.server.value = ""

    def _unsaved_changed(self, path: str) -> None:
        self._kept_edits.changed(path)
        self._post(self._say_unsaved)

    def _say_unsaved(self) -> None:
        count = len(self._modified)
        self.layout.marked = sorted(self._modified)
        self.has_unsaved.value = count > 0
        if count:
            self.unsaved.text = f"{count} file{'s' if count > 1 else ''} not saved"

    def _open_saying(self, path: str, text: str) -> None:
        """The status line has a file's name once it is the current one, and again once a notebook is read: both come later."""
        self._open(path)
        self._say_of(path, text)

    def _say_of(self, path: str, text: str) -> None:
        self.status.value = text
        self._said = (path, text)

    def _refresh_status(self) -> None:
        if self._notebooks.has(shown := self.current_file.value):
            self.status.value = status_line(shown, shown not in self._modified)
        elif self._path is None:
            self.status.value = "" if shown else "No file open"
        elif self._path in self._library:
            self.status.value = f"{self._path} (read-only)"
        else:
            self.status.value = status_line(self._path, not self.modified)

    def _go_to_line(self, path: str, line: int, *, focus: bool = True) -> None:
        self._open(path, focus=focus)
        document = self._documents.get(path)
        if document is not None:
            document.jump_to(line, 0)
        elif self._notebooks.has(path):
            self._notebooks.go_to_line(path, line)

    def _caret_moved(self, path: str) -> None:
        self._show_caret(path)
        if path == self._path and path not in self._library:
            self._post(lambda: self._look_at_caret(path))  # once the edit that moved it is told

    def _look_at_caret(self, path: str) -> None:
        if path == self._path and path in self._documents and not self._neovim.offers_words(path):
            self._place.moved(path, self._documents[path], names=not self._neovim.lights_names(path))

    def _say_call(self) -> None:
        document = self._current_document()
        said = document is not None and self._path not in self._library and self._place.say_call(self._path, document)
        if not said and not self._notebooks.say_call():
            self.status.value = "The caret is not among a call's arguments"

    def _show_caret(self, path: str | None) -> None:
        self._neovim.caret_moved(path)
        self._outline.caret_moved(path)
        self._git.caret_moved(path if path == self._path else None)
        document = self._documents.get(path) if path == self._path else None
        if document is None:
            self.caret_place.value = ""
            return
        block, byte = document.caret
        text, selections = document.text, document.selections
        column = len(line_of(text, block).encode()[:byte].decode("utf-8", "ignore"))
        more = f"{len(selections)} carets" if len(selections) > 1 else selected_words(lines_of(text), document.selection)
        self.caret_place.value = f"Ln {block + 1}, Col {column + 1}" + (f" ({more})" if more else "")


_LINE_EDITS = {
    "Toggle Comment": "comment",
    "Move Line Up": "move_up",
    "Move Line Down": "move_down",
    "Duplicate Line": "duplicate",
    "Delete Line": "remove",
}
_MORE_CARETS = {
    "Select Next Match": "next_match",
    "Select All Matches": "all_matches",
    "Add Caret Above": "above",
    "Add Caret Below": "below",
}
_BUILD_COMMANDS = {
    "Build": "build",
    "Reconfigure": "reconfigure",
    "Wipe and Rebuild": "wipe_rebuild",
    "Clean": "clean",
    "Make a Package": "package",
}


_NEED_FOLDER = {*_BUILD_COMMANDS, "Check the Code", "Build Target\u2026", "Run Test\u2026", "Build Folder\u2026", "Build Profile\u2026", "Go Module\u2026", "Install\u2026", "Compare Build Folders\u2026"}

_FOLDER_CHOICES = {
    "Build Folder\u2026": "Which build folder is used from now on?",
    "Build Profile\u2026": "Which profile is built and tested from now on?",
    "Go Module\u2026": "Which module is built and tested from now on?",
}


def build_window(core: Core, initial=None) -> prism.Model:
    source = FileTree(core.workspace.root, core.workspace.files(), core.workspace.folders())
    keys, key_problems = keys_of(core.settings.current)
    for problem in key_problems:
        _LOGGER.warning("a key in the settings is not used: %s", problem)

    window = with_fields(_Window, core, source, keys)(core, source, initial)
    window._post(core.settled.set)  # runs once the window does
    return window
