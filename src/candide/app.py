"""The Candide window: files on the left, editors in the middle, problems below."""

import concurrent.futures
import contextlib
import contextvars
import functools
import itertools
import json
import logging
import os
import pathlib
import queue
import re
import threading
from collections.abc import Callable

import prism
from prism import icons

from candide.core import markdown_tables, navigation, pasted_pictures, server_choice, setup, text_edits, tools
from candide.core.build_system import NO_TARGETS, NOTHING_TO_BUILD, TITLES, WITH_TARGETS, WITH_TESTS, build_system
from candide.core.code_model import RENAME_COMMANDS, CommandError, RenameError
from candide.core.core import Core
from candide.core.documents import NotTextError
from candide.core.files import read_json, read_regular, save_text, write_atomic
from candide.core.edits import apply_edits, changed_span
from candide.core.mermaid import block_index_at, mermaid_blocks, parse
from candide.core.page_drawings import DIAGRAM, diagram_at, with_drawings
from candide.core.page_notes import as_github
from candide.core.languages import Server
from candide.core.indent import Indent, editorconfig, indent_of
from candide.core.on_save import tidied
from candide.core.location import Location, Range, byte_to_utf16, utf16_to_byte
from candide.core.panels import BOTTOM_SIZE, across, holds, panel_names, shown
from candide.core.project_changes import is_ours, touches_files
from candide.core.recent import RecentFiles, RecentFolders
from candide.core.serial_port import SPEEDS
from candide.core.syntax_download import DownloadError, default_folder, download, is_complete
from candide.core.workspace import is_library, is_network_path, names_a_project_file
from candide.core.wrapping import wraps
from candide.ui import breakpoint_marks, cell_exports, describe_side, hints, menus, panel_icons
from candide.ui.at_caret import AtCaret
from candide.ui.bookmarks_window import BookmarksSide
from candide.ui.clipboard import copy_text
from candide.ui.commit_checks_offer import CommitChecksOffer
from candide.ui.crate_offer import CrateOffer
from candide.ui.folder_offer import FolderOffer
from candide.ui.cube_offer import CubeOffer
from candide.ui.code_font import CodeFont
from candide.ui.console_window import ConsoleSide
from candide.agents.issue_prompt import selection_task
from candide.ui.context_menus import editor_items, notebook_items, output_items, selected_lines, selected_text, selected_words, tab_items
from candide.ui.editor_keys import select, undone_apart
from candide.ui.editor_lsp import (
    EditorLsp,
    answer_of,
    byte_position,
    is_outside,
    line_of,
    lines_of,
    location_at,
    marks_of,
)
from candide.ui.debug_panel import (
    CallStackSource,
    ExceptionFiltersSource,
    VariablesSource,
    WatchesSource,
)
from candide.ui.debug_window import DebugSide
from candide.ui.describe_side import DescribeSide
from candide.ui.diagnostic_hover import diagnostic_rows, hover_text, line_text
from candide.ui.compare_files import FileComparison
from candide.ui.editor_settings import follow_settings
from candide.ui.extract_side import ExtractSide
from candide.ui.failures import FailureSide
from candide.ui.fitting_panels import FittingPanels
from candide.ui.go_to_place import LINE_PREFIX
from candide.ui.grow_selection import GrowSelection
from candide.ui.files import FileTree
from candide.ui.git_view import DIFF_LANGUAGE, FETCH, MORE, PULL, PUSH
from candide.ui.agents_window import NEW_SESSION, MORE as AGENTS_MORE, NO_SESSION, OWN_COPY, THIS_COMPUTER, THIS_FOLDER, ActionRows, AgentsSide
from candide.ui.disk_changes import changed_texts
from candide.ui.http_window import HttpRequests
from candide.ui.image_offer import ImageOffer
from candide.ui.names_offer import NamesOffer
from candide.ui.names_offered import NamesOffered, opens_after
from candide.ui.other_places import OtherPlaces
from candide.ui.peek_side import PeekSide
from candide.ui.review_window import ALL_REVIEWED, ReviewSide, is_review_key, review_title
from candide.ui.github_window import GitHubRows, GitHubSide, is_github_key, thread_title
from candide.plugins.github_model import VERDICTS
from candide.plugins.hdl_project import is_source
from candide.ui.pull_review_view import ReviewFiles
from candide.ui.pull_review_window import PullReviewSide, is_pull_key, pull_title
from candide.ui.ci_window import is_run_key, run_title
from candide.ui.release_window import is_release_key, release_title
from candide.ui.file_moves import FileMoves
from candide.ui.file_pages import FilePages, is_page_key, page_path
from candide.ui.test_switch import TestSwitch
from candide.ui.value_page import is_value_key, value_of
from candide.ui.files_window import FilesSide
from candide.ui.folded_code import FoldedCode
from candide.ui.log_window import ChangedFiles, LogTable
from candide.ui.git_window import ChangeRows, GitSide, tab_title
from candide.ui.kernel_names import KernelNames
from candide.ui.needed_imports import NeededImports
from candide.ui.neovim_window import NeovimSide
from candide.ui.board_window import BoardSide
from candide.ui.check_side import CheckSide
from candide.ui.find_errors_window import FindErrorsSide
from candide.ui.memory_window import MemorySide, VariableTable
from candide.ui.monitor_window import MonitorSide, ProgramTable
from candide.ui.news import NewsSide
from candide.ui.notebook_tools import NotebookTools
from candide.ui.notebook_window import NotebookSide
from candide.ui.new_project import NewProjectSide, OTHER_PLACEHOLDER, trust_question
from candide.ui.served_offer import ServedOffer
from candide.ui.server_looks import ServerLooks
from candide.ui.settings_window import KEYMAPS, KEYS_HINT, OWN_FONT, OWN_SHELL, THEMES, WRAPS, ZOOMS, KeysTable, SettingsSide, apply_look, is_light, keys_of
from candide.ui.tests_panel import ASK, NO_TESTS, TestsSide
from candide.ui.tests_view import TestsTree
from candide.ui.kept_edits import KeptEdits
from candide.ui.herdr_window import MORE as HERDR_MORE, HerdrSide, HerdrTree
from candide.ui.kept_rows import TAKE_BACK
from candide.ui.kept_versions import KeptVersions
from candide.ui.tabs import TabsSide, reads_files
from candide.ui.tidy_code import TidyCode
from candide.ui.tidy_fixes_side import TidyFixesSide
from candide.ui.terminal_window import RENAME, RESTART, TerminalSide
from candide.ui.arduino_window import ArduinoSide
from candide.ui.assembly_tab import ASSEMBLY_KEY, AssemblySide
from candide.ui.module_map_tab import MODULES_KEY, VIEWS, MatrixRows, ModuleMapSide
from candide.ui.trends_panel import TRENDS_KEY, TrendRows, TrendsSide
from candide.ui.blocks_tab import BLOCKS_KEY, BlocksSide
from candide.ui.chip_tab import CHIP_KEY, HOW as CHIP_HOW, ChipSide, part_rows, step_rows, use_rows
from candide.ui.papers_side import PapersSide
from candide.ui.profile_tab import BY_FUNCTION, COUNTED as PROFILE_COUNTED, HOW as PROFILE_HOW, PROFILE_KEY, FunctionRows, ProfileSide
from candide.ui.own_commands_window import OwnCommandsSide
from candide.ui.rst_pages import RstPages, is_rst
from candide.ui.run_window import RunSide
from candide.ui.struct_layout_side import StructLayoutSide
from candide.ui.timing_tab import COMMAND as _TIME, HOW as TIMING_HOW, TIMING_KEY, TimingRows, TimingSide
from candide.ui.unbuilt_file import UnbuiltFile
from candide.ui.waves_tab import HOW as WAVES_HOW, WAVES_KEY, SignalTree, WavesSide
from candide.ui.window_commands import register_window_commands
from candide.ui.window_tab import COMMAND as _WINDOW_PICTURE, SIZES as _WINDOW_SIZES, THEMES as _WINDOW_THEMES, WINDOW_KEY, WindowSide
from candide.ui.window_tools import WindowTools
from candide.ui.window_tree import WidgetSource
from candide.ui.workflows_offer import WorkflowsOffer
from candide.ui.wraps_window import REDOWNLOAD_QUESTION, WrapsSide
from candide.plugins.compiler_column import column_said
from candide.plugins import coverage_model
from candide.plugins.pytest_tests import has_tests
from candide.ui.menu_bar import MenuBar
from candide.ui.meson_panel import Items, OptionsTable, Rows
from candide.ui.build_setup import BUILDTYPES
from candide.ui.meson_window import MesonSide, more_items
from candide.ui.targets_tree import TargetsTree
from candide.ui.diagram_export import ExportMenu
from candide.ui.diagram_tab import DiagramTabs, diagram_title, is_diagram_key
from candide.ui.offers import Offer, Offers
from candide.ui.page_links import follow, line_of_fragment, open_web
from candide.ui.open_name import OpenName
from candide.ui.page_pictures import PagePictures
from candide.ui.palette import PROMPT, summary
from candide.ui.packages_window import THE_PROJECT, PackageTable
from candide.ui.project_changes import ProjectChanges
from candide.ui.outline_window import OutlineSide, OutlineSource
from candide.ui.python_window import PythonSide
from candide.ui.dropped_files import take_dropped
from candide.ui.problems import ProblemsTree, cell_of, count_text
from candide.ui.quit_window import QuitSide
from candide.ui.quick_open import distinct
from candide.ui.quick_open_window import QuickOpenSide
from candide.ui.rename import by_file, rename_summary, uniform_ranges, word_at
from candide.ui.script_results import ScriptResults
from candide.ui.search import Hit, use_label
from candide.ui.search_view import HitsTree
from candide.ui.search_window import SearchSide
from candide.ui.symbol_graph_panel import (
    MoreSource,
    SymbolGraphPanel,
)
from candide.ui.setup_window import SetupSide
from candide.ui.snippets_window import SnippetsSide
from candide.ui.spelling_side import SpellingSide
from candide.ui.suggestions_side import SuggestionsSide
from candide.ui.start_tab import START_KEY, StartTab
from candide.ui.start_window import shown as shown_folder
from candide.ui.unsaved import Unsaved
from candide.ui.symbols import (
    FILE_PREFIX,
    WORKSPACE_PREFIX,
)

_LOGGER = logging.getLogger(__name__)
_PLACE = re.compile(r"^(.*):(\d+):(\d+)$")
_MAX_LAYOUT_BYTES = 1_000_000
_MAX_LIBRARY_BYTES = 20_000_000
_FACTS_AT_ONCE = 200  # files whose new problems and coverage are shown in one go
NEWS_SECONDS = 20.0  # what a language server had to say stays in the status bar
_STOP_SECONDS = 5  # for a busy window to say whether it would lose something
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
    ".md": "markdown",
    ".markdown": "markdown",
}
_WRITTEN_AS = {".overlay": ".dts", ".conf": ".ini"}  # where no definition of colours names the first
_DIFF_ENDINGS = (".diff", ".patch")


_CHOOSE_SERVER = "language.choose_server"
_INSTALL_SERVER = "language.install_server"
_UPDATE_SERVERS = "language.update_servers"
# these two set the status themselves, on the UI thread, when they switch servers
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


def highlight_of(core: Core, path: str) -> str:
    language = core.languages.for_path(path)
    if language is not None and language.highlight:
        return language.highlight
    if path.lower().endswith(_DIFF_ENDINGS):
        return DIFF_LANGUAGE
    file = pathlib.PurePath(path)
    if prism.has_syntax and (name := prism.syntax_for(file.name) or prism.syntax_for(f"x{_WRITTEN_AS.get(file.suffix, '')}")):
        return name
    return _EXTENSIONS.get(file.suffix.lower(), "")


# The tools that open as a tab among the files.
_TOOL_TITLES = {
    START_KEY: "Start", TRENDS_KEY: "Trends", MODULES_KEY: "Module map", ASSEMBLY_KEY: "Assembly", WAVES_KEY: "Waves",
    BLOCKS_KEY: "Block Diagram", CHIP_KEY: "Chip", PROFILE_KEY: "Profile", TIMING_KEY: "Time", WINDOW_KEY: "Window",
}


def _tab_title(key: str, library: set[str]) -> str:
    if key in _TOOL_TITLES:
        return _TOOL_TITLES[key]
    if is_page_key(key):
        return pathlib.PurePath(page_path(key)).name
    if is_value_key(key):
        return value_of(key)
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
    with contextlib.suppress(OSError), os.scandir(folder) as entries:
        return any(entry.name.endswith(".xml") for entry in entries)
    return False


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


def _valid_carets(carets) -> dict[str, tuple[int, int]]:
    """Where the caret of each file was: (line, byte)."""
    if not isinstance(carets, dict):
        return {}
    return {
        path: (at[0], at[1])
        for path, at in carets.items()
        if isinstance(at, list) and len(at) == 2 and all(type(number) is int and 0 <= number < 1 << 31 for number in at)
    }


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
        self._busy = ""  # what the status says of the command that runs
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
        self._leaving = threading.Lock()  # between a call posted and the window that stops running them
        core.set_poster(self._post_for_core)
        core.on_ui_thread = lambda: threading.get_ident() == self._logic_thread
        register_window_commands(core)
        self._tools = WindowTools(self)
        core.current_line = self._caret_line
        core.panels.add("files", "Files", self._build_files, area="left", icon=panel_icons.FILES)
        self._outline = OutlineSide(self)
        self._bookmarks = BookmarksSide(self)
        core.panels.add("problems", "Problems", self._build_problems, area="bottom", icon=panel_icons.PROBLEMS)
        self._search = SearchSide(self)
        self._consoles = ConsoleSide(self)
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
        system = self._meson.system
        if system in WITH_TARGETS:
            core.panels.add(system, TITLES[system], self._meson.build_panel, area="right", icon=panel_icons.MESON)
        self._waves = WavesSide(self)
        self._blocks = BlocksSide(self)
        self._chip = ChipSide(self)
        self._profile = ProfileSide(self)
        self._window_tab = WindowSide(self)
        self._timing = TimingSide(self)
        self._runs = RunSide(self)
        self._own_commands = OwnCommandsSide(self)
        self._watched_runs = FindErrorsSide(self)
        self._check = CheckSide(self)
        self._snippets = SnippetsSide(self)
        self._file_pages = FilePages(self)
        self._comparison = FileComparison(self)
        self._own_names = NamesOffered(self)
        by_pytest = core.tests is not None and has_tests(core.workspace.root, core.workspace.files(), system)
        if system in WITH_TESTS or by_pytest:
            self._tests = TestsSide(self, copy_text, system if system in WITH_TESTS else None, by_pytest)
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
        self._new_project = NewProjectSide(self)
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
        self.layout.value, places = self._initial_layout()
        places["closed"] = self._closed_with_held_back(self.layout.value, places)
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
        self._unsubscribers.append(core.facts.observe(self._facts_changed, kinds=("diagnostic", coverage_model.KIND)))
        self._news_leaves = threading.Timer(0, lambda: None)
        self._unsubscribers.append(core.observe_status(self._server_status))
        self._unsubscribers.append(lambda: self._news_leaves.cancel())
        self._unsubscribers.append(core.output.observe(self._consoles.output_arrived, past=self._consoles.show_past))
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
        self.rename_name.on_submit(self._rename)
        self._files = FilesSide(self)
        self._moves = FileMoves(self)
        self.editor_menu.on_open(self._editor_menu_items)
        self.editor_menu.on_choice(self._editor_menu_choice)
        self.problems_menu.on_choice(self._problems_menu_choice)
        self.problems_menu.on_open(self._problems_menu_items)
        self.unsaved.observe(lambda _clicks: self._tabs.save_all())
        self._refresh_status()
        self._start = StartTab(self, self._keys)
        self._git.start()
        self._agents.start()
        if self._python is not None:
            self._python.refresh()
        self._board.start()
        self._setup.start()
        self._terminals.start()
        if self._github is not None:
            self._github.start()
        self._syntax_downloads = self._syntax_asked = False
        self._start_syntax()
        self._settings_changed(core.settings.current)  # PRISM starts dark, with a page's margins
        prism.on_theme_change(self._theme_changed)
        for fact in core.facts.all(coverage_model.KIND):
            self.tree_source.set_coverage(fact.location.path, coverage_model.counts([fact]))
        self.files.expand(self.tree_source.root_at(0))
        self.problems_source.open, self.problems_source.open_place = self._open_problem, self._open_noted_place
        self.problems.observe_activate(self.problems_source.activate)
        # Kept from the last session, in a folder a cloned project could ship.
        self.problems_source.set_all(
            [fact for fact in core.facts.all("diagnostic") if names_a_project_file(fact.location.path)]
        )
        self._show_problems()
        self._show_recent()
        self._kept_edits.start(functools.partial(self._reopen_files, self._saved_files()))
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

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.menu_bar(lambda: self._menu_bar.build(vb)),
                vb.popup(self.quick_open, self._quick.build),
                vb.popup(self.setup_popup, self._meson.form.build),
                vb.popup(self.rename_popup, self._build_rename),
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
                vb.popup(self.np_list_popup, self._new_project.build_list),
                vb.popup(self.np_form_popup, self._new_project.build_form),
                vb.popup(self.np_trust_popup, self._new_project.build_trust),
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
            start=(_START, "Start", self._start.build),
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
        if label == "Save":
            self._save()
        elif label == "New Project\u2026":
            self._new_project.show_list()
        elif label == "Open Folder\u2026":
            prism.choose_files(self._folder_picked, kind="folder", title="Open Folder")
        elif label == "Open Recent\u2026":
            self._choose_recent_folder()
        elif label == "Go to File\u2026":
            self._quick.show()
        elif label == "Command Palette\u2026":
            self._quick.show(PROMPT)
        elif label == "Find in Files\u2026":
            self._search.show()
        elif label == "Replace in Files\u2026":
            self._search.show(replacing=True)
        elif label == "Settings\u2026":
            self._settings.show()
        elif label == "Update from Template":
            self._new_project.update_project()
        elif label == "Set Up Tools\u2026":
            self._setup.show()
        elif label == "New File\u2026":
            self._files.new_file()
        elif label == "Compare With\u2026":
            self._comparison.ask(self.current_path)
        elif label == "Compare With Clipboard":
            self._comparison.with_clipboard()
        elif label == "Deleted Files\u2026":
            self._kept.show_deleted()
        else:
            self._tabs.chosen(label)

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
        self._busy = self.status.value = f"{menus.said(name)}\u2026"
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

    def _say_how_far(self, said: str) -> None:
        """Of the command that runs; not over what was said since."""
        if self._busy and self.status.value.startswith(self._busy):
            self.status.value = f"{self._busy} {said}"

    def _offer_what_lacks(self, error: str) -> None:
        """A command that needs a program says where to get it; here is the way there."""
        if "Set Up Tools" in error:
            said = error.partition(": ")[0]
            self._offers.make(Offer(_LACKING, f"{said[:1].upper()}{said[1:]}.", "Set Up Tools\u2026", lambda: self._setup.show(), "Not now", kept=False, first=True))

    def _command_done(self, name: str, future, again: Callable[[], object] = lambda: None) -> None:
        self._busy = ""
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
            "Go to Definition": self._go_to_definition,
            "Go to Declaration": self._go_to_declaration,
            **{label: functools.partial(self._other_places.act, label) for label in ("Go to Implementation", "Go to Type Definition")},
            "Show Definition Here": self._peek.ask,
            "Manual Page": self._show_manual_page,
            "Last Edit": self._go_to_last_edit,
            "Find References": self._find_references,
            "Switch Header/Source": self._switch_header_source,
            "Switch Code/Test": self._test_switch.go,
            "Rename Symbol\u2026": self._show_rename,
            "Go to Symbol in File\u2026": functools.partial(
                self._quick.show, FILE_PREFIX
            ),
            "Go to Symbol in Project\u2026": functools.partial(
                self._quick.show, WORKSPACE_PREFIX
            ),
            "Go to Matching Bracket": lambda: self._at_caret(lambda document, _line: document.go_to_bracket()),
            "Go to Line\u2026": functools.partial(self._quick.show, LINE_PREFIX),
            "Next Problem": functools.partial(self._step_problem, True),
            "Previous Problem": functools.partial(self._step_problem, False),
            "Back": self._go_back,
            "Forward": self._go_forward,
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
        document = self._documents.get(self._path) if self._path else None
        if document is not None and self._path not in self._library:
            self._show_history(self._path, selected_lines(document.selection), document.text)

    def _ask_about_selection(self) -> None:
        """Whole lines; the caret's when nothing is selected."""
        document = self._documents.get(self._path) if self._path else None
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

    def _go_to_definition(self) -> None:
        if not self._notebooks.go_to_definition():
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
                            answer_of(definitions) or [],
                            answer_of(declarations) or [],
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
                    next(iter(answer_of(future) or []), None),
                    "No declaration found",
                )
            )
        )

    def _jump_to(self, here, target, missing: str) -> None:
        if target is None:
            self.status.value = missing
            return
        if here is not None:
            self._jumps.jumped(here)
        self._show_location(target)

    def _show_location(self, target) -> None:
        if self._notebooks.go_to_code(target):
            return
        path = os.path.normpath(self.core.workspace.root / target.path) if is_outside(target.path) else target.path
        self._open(path)
        opened = self.core.documents.get(path)
        key = opened.path if opened is not None else path
        if key in self._documents:
            self._select(key, self._documents[key].text, target.range)
        elif self._notebooks.has(path):
            self._notebooks.go_to_line(path, target.range.start.line)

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

    def _go_back(self) -> None:
        target = self._jumps.back(self._here())
        if target is not None:
            self._show_location(target)

    def _go_forward(self) -> None:
        target = self._jumps.forward(self._here())
        if target is not None:
            self._show_location(target)

    def _note_edit(self, path: str) -> None:
        if path in self._documents:
            document = self._documents[path]
            self._edited_places.edited(path, *document.caret, document.text.count("\n") + 1)

    def _go_to_last_edit(self) -> None:
        here = self._here()
        place = self._edited_places.back(self._path, here.range.start.line if here is not None and here.path == self._path else -1)
        if place is None:
            self.status.value = "Nothing was edited yet"
            return
        path, line, byte = place
        if here is not None:
            self._jumps.jumped(here)
        self._open(path)
        if path in self._documents:
            self._documents[path].jump_to(line, byte)

    def _name_at_caret(self) -> tuple:
        """Its place and itself, in a file or a notebook's cell."""
        return self._notebooks.name_at_caret() or (self._caret_location(), self._word_at_caret())

    def _find_references(self) -> None:
        here, name = self._name_at_caret()
        if here is None:
            return
        self.status.value = f"Looking for the uses of {name}\u2026"
        self.core.code_model.references_async(here).add_done_callback(
            lambda future: self._post(lambda: self._references_found(here, name, future))
        )

    def _references_found(self, here, name: str, future) -> None:
        """A list to pick from; in the Search panel for who went on working, since a server can take many seconds."""
        places = [
            place for place in self._notebooks.once(answer_of(future) or []) if not is_outside(place.path)
        ]
        if not places:
            self.status.value = f"No use of {name} found"
            return
        said = f"{len(places)} use{'s' if len(places) > 1 else ''} of {name}"
        hits = [self._hit_at(place) for place in places]
        in_cells = [self._notebooks.said_of(place) for place in places]
        # simplify: the Search panel opens files, not cells: a list with cells is only the one to pick from
        keep = None if any(in_cells) else functools.partial(self._search.show_places, hits, said)
        if keep is not None and (self.quick_open.open or self._name_at_caret()[0] != here):
            keep()
            self.status.value = f"{said}: in the Search panel"
            return
        self.status.value = said
        rows = [
            (cell or use_label(hit), functools.partial(self._jump_to, here, place, ""))
            for cell, hit, place in zip(in_cells, hits, places)
        ]
        self._quick.choose(rows + ([("Show them in the Search panel", lambda: self._show_places(keep))] if keep else []), said)

    def _show_places(self, keep) -> None:
        keep()
        self._reveal_panel("search")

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
            lambda future: self._post(lambda: self._switched(here, answer_of(future)))
        )

    def _switched(self, here, path: str | None) -> None:
        if path is None or is_outside(path):
            self.status.value = "No matching header or source"
            return
        self._jumps.jumped(here)
        self._open(path)

    def close(self, *, leave: bool = False) -> None:
        """Ends the window, and the core with it; `leave` keeps the core for a next window."""
        if self._closed:
            return
        self.core.settled.set()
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
        try:
            for last in (self._kept_edits.stop, self._save_layout, self._folded.stop):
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
            open_at=lambda target: self._jump_to(self._here(), target, ""),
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
            open_at=lambda target: self._jump_to(self._here(), target, ""),
            new_document=self.new_document,
            menu_for=self._diagram_menu,
            retitle=self._retitle,
            light=is_light(self.core.settings.current),
        )
        self._post(self._diagram_tabs.show_known)

    def _diagram_menu(self, diagram_of, title: str, acts=None) -> ExportMenu:
        return ExportMenu(diagram_of, title, self.core.workspace.root, lambda text: setattr(self.status, "value", text), acts)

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

    def _step_talk(self, forward: bool) -> None:
        if self._pulls is not None:
            self._pulls.step_talk(forward)

    def _next_review_file(self) -> None:
        if self._pulls is not None:
            self._pulls.next_file()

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
        sits on a side bar, else shows its tab."""
        self.let_in_panel(name)
        if name in self.layout.closed:
            self._reopen_panel(name)
        if any(entry["name"] == name for entry in self.layout.auto_hidden):
            self.layout.auto_open = name
            return
        self._raise_panel(name)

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

    def _reset_layout(self) -> None:
        _, folded = self.core.panels.default_layout(_START)
        files = self.open_files.to_list()
        self.layout.floating = []
        self.layout.closed = self.core.panels.held_back
        self.layout.auto_open = ""
        self.layout.auto_hidden = folded
        shown_one = files.index(self.current_file.value) if self.current_file.value in files else 0
        self.layout.value = prism.dock_group(*(files or [_START]), active=shown_one)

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
                    lambda: vb.tree(self.symbol_more, detail=False, filter=True),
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
        elif label == "Build Folder\u2026":
            names = self._meson.call("folders") or []
            self._choose(
                names,
                lambda name: self._run_command(self._meson.command("select"), name=name),
                "Which build folder is used from now on?",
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
        elif label == "Build Profile\u2026":
            self._choose(
                self._meson.call("folders") or [],
                lambda name: self._run_command(self._meson.command("select"), name=name),
                "Which profile is built and tested from now on?",
            )
        elif label == "Go Module\u2026":
            self._choose(
                self._meson.call("folders") or [],
                lambda name: self._run_command(self._meson.command("select"), name=name),
                "Which module is built and tested from now on?",
            )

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
        if label == "Run File":
            self._runs.file()
        elif label == "Run Target\u2026":
            self._runs.choose_target()
        elif label == "Run Options\u2026":
            self._runs.show()
        elif label == "My Commands\u2026":
            self._own_commands.choose()
        elif label == "Profile File":
            self._profile.profile_file()
        elif label == "Profile Target\u2026":
            self._profile.choose_target()
        elif label == "Profile Compile Time":
            self._profile.compile_time()
        elif label == "What Fills a Program\u2026":
            self._profile.choose_sizes()
        elif label == "Stack of a Program\u2026":
            self._profile.choose_stack()
        elif label == "Time It\u2026":
            self._timing.choose()
        elif label == "Show Its Window\u2026":
            self._window_tab.choose()
        elif label == "Simulate":
            self._waves.simulate()
        elif label == "Find Memory Errors\u2026":
            self._watched_runs.choose()
        elif label == "Prove Assertions":
            self._waves.prove()
        elif label == "New Test Bench":
            self._waves.new_bench()
        elif label == "Run Selected Lines":
            self._scripts.act(label)
        elif label == "Run Again":
            self._runs.again()
        elif label in _TEST_ITEMS:
            self._on_tests(_TEST_ITEMS[label])
        elif label == "Python Environment\u2026":
            self._python.show()
        elif label == "Stop":
            self._run_command("window.stop", worker=self.core.builder)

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

    def _refuse_library(self, verb: str) -> bool:
        """True, saying so, when the shown tab is a library file."""
        if self._path not in self._library:
            return False
        self.status.value = f"{pathlib.PurePath(self._path).name} is a library file: it is not {verb}"
        return True

    def _edit_chosen(self, label: str) -> None:
        action = {
            "Undo": lambda: self._step_history("undo"),
            "Redo": lambda: self._step_history("redo"),
            "Find": lambda: self._find("open_find"),
            "Replace": lambda: self._find("open_find", replace=True),
            "Find Next": lambda: self._find("find_step", 1),
            "Find Previous": lambda: self._find("find_step", -1),
            **{label: functools.partial(self._edit_lines, what) for label, what in _LINE_EDITS.items()},
            **{act: functools.partial(self._change_text, act) for act in text_edits.ACTS},
            **{label: functools.partial(self._add_carets, where) for label, where in _MORE_CARETS.items()},
            "Expand Selection": self._grow.expand,
            "Shrink Selection": self._grow.shrink,
            "Select to Matching Bracket": lambda: self._at_caret(lambda document, _line: document.go_to_bracket(select=True)),
            "Undo File Changes": self._changes.undo,
            "Format Document": self._format_document,
            "Format Selection": functools.partial(self._format_document, selection=True),
            "Organize Imports": self._tidy_code.organize_imports,
            "Quick Fix\u2026": self._quick_fix,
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

    def _edit_lines(self, what: str) -> None:
        if self._path in self._library:
            self.status.value = "This file is not the project's: it is not edited here"
        else:
            self._at_caret(lambda document, _line: document.edit_lines(what))

    def _change_text(self, act: str) -> None:
        document = self._documents.get(self._path)
        if document is None or self._refuse_library("edited here"):
            return
        edits = text_edits.edits_of(act, document.text, document.selections)
        if not edits:
            self.status.value = "Select the lines to sort first" if act == "Sort Lines" else "Nothing to change here"
            return
        with undone_apart(document):
            for start, end, new in edits:
                document.replace(start, end, new)
        if len(edits) == 1:
            (start, _end, new), = edits
            select(document, [(start, text_edits.end_of(start, new))])

    def _copy_github_link(self) -> None:
        """To the selected lines, or the caret's."""
        document, path = self._documents.get(self._path), self._path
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

    def _formatting(self, path: str, lines: tuple[int, int] | None = None):
        indent = self._indents[path]
        return self.core.code_model.formatting_async(path, indent.width, not indent.tabs, lines)

    def _find(self, method: str, *args, **keywords) -> None:
        document = self._documents.get(self._path) if self._path else None
        if document is not None:
            getattr(document, method)(*args, **keywords)

    def _step_history(self, step: str) -> None:
        if self._neovim.step_history(step):
            return
        document = self._documents.get(self._path) if self._path else None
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
        if name := self._word_at_caret():
            self._file_pages.open_manual(name)
        else:
            self.status.value = "Put the caret on the name of a function first"

    def _at_caret(self, act) -> None:
        document = self._documents.get(self._path)
        if document is not None:
            act(document, document.caret[0])

    def _quick_fix(self) -> None:
        here = self._selected_location()
        if here is None:
            self.status.value = "Open a file first"
            return
        self.core.code_model.code_actions_async(here).add_done_callback(
            lambda future: self._post(lambda: self._fixes_found(here.path, future))
        )

    def _fixes_found(self, path: str, future) -> None:
        try:
            actions = future.result()
        except Exception as error:
            _LOGGER.exception("quick fixes failed")
            self.status.value = f"Quick fixes failed: {error}"
            actions = []
        titles = distinct([action.title for action in actions])
        here = [*self._spelling.fixes(path), *self._tidy_fixes.fixes(path), *self._extract.fixes(path), *self._describe.fixes(path)] if path == self._path else []
        rows = [*here, *((title, functools.partial(self._apply_fix, path, action)) for title, action in zip(titles, actions))]
        if rows:
            self._quick.choose(rows, "Fix it how?")
        elif not future.exception():
            self.status.value = "No quick fix here"

    def _apply_fix(self, path: str, action) -> None:
        self._changes.make(action.title, action.edits, functools.partial(self._run_fix_command, path, action))

    def _run_fix_command(self, path: str, action) -> None:
        if action.command is None:
            return
        if action.command.name in RENAME_COMMANDS:
            self._show_rename()
            return
        asked_on = {name: document.text for name, document in self._documents.items()}
        self.core.code_model.run_command_async(path, action.command).add_done_callback(
            lambda future: self._post(lambda: self._command_ran(action.title, asked_on, future))
        )

    def _command_ran(self, title: str, asked_on: dict[str, str], future) -> None:
        try:
            edits = future.result()
        except CommandError as error:
            self.status.value = f"{title}: {error}"
            return
        now = {edit.path: self._documents[edit.path].text for edit in edits if edit.path in self._documents}
        if any(asked_on.get(path) != text for path, text in now.items()):
            self.status.value = f"{title}: the file changed meanwhile, try again"
            return
        self._changes.make(title, edits)

    def _apply_everywhere(self, edits) -> list[str]:
        """The files left as they were: a link's, or one that cannot be written."""
        inside = by_file([edit for edit in edits if not is_outside(edit.path)])
        return [path for path, group in inside.items() if not self._could_apply(path, group)]

    def _could_apply(self, path: str, edits: list) -> bool:
        try:
            self._apply_edits(path, edits)
        except (OSError, ValueError):
            _LOGGER.exception("%s was not edited", path)
            return False
        return True

    def _format_document(self, selection: bool = False) -> None:
        path = self._path
        if path is None or self.core.documents.get(path) is None:
            self.status.value = "Open a file to format"
            return
        asked_on = self._documents[path].text
        lines = selected_lines(self._documents[path].selection) if selection else None
        if _is_markdown(path):
            self._align_tables(path, lines)
            return
        self._formatting(path, lines).add_done_callback(
            lambda future: self._post(lambda: self._formatted(path, asked_on, future))
        )

    def _align_tables(self, path: str, lines: tuple[int, int] | None) -> None:
        text = self._documents[path].text
        rows = text.split("\n")
        first, last = lines or (1, len(rows))
        aligned = markdown_tables.aligned("\n".join(rows[first - 1 : last]))
        new = "\n".join([*rows[: first - 1], aligned, *rows[last:]])
        if new != text:
            self._replace_text(path, new)
        self.status.value = "Its tables are aligned" if new != text else "Nothing to align in it"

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

    def _word_at_caret(self) -> str:
        if (here := self._caret_location()) is None:
            return ""
        block, byte = self._documents[here.path].caret
        return word_at(self._open_text(here.path).split("\n")[block], byte)

    def _show_in_waves(self) -> None:
        self._waves.show_named(list(filter(None, [self._word_at_caret()])))

    def _show_in_blocks(self) -> None:
        if (here := self._caret_location()) is not None:
            self._blocks.show_code(here.path, here.range.start.line)

    def _show_on_chip(self) -> None:
        if (here := self._caret_location()) is not None:
            self._chip.show_code(here.path, here.range.start.line)

    def _show_rename(self) -> None:
        here, word = self._name_at_caret()
        if here is None:
            return
        if not word:
            self.status.value = "No symbol at the caret to rename"
            return
        self._rename_at = (here, word)
        self.rename_title.value = f"Rename {word} to"
        self.rename_name.value = word
        self.rename_popup.open = True
        self.rename_name.focus()

    def _rename(self, new_name: str) -> None:
        self.rename_popup.open = False
        here, old = self._rename_at
        new_name = new_name.strip()
        if not new_name or new_name == old:
            return
        self.core.code_model.rename_async(here, new_name).add_done_callback(
            lambda future: self._post(lambda: self._renamed(f"Rename {old} to {new_name}", future, old))
        )

    def _renamed(self, title: str, future, old: str = "") -> None:
        try:
            edits = future.result()
        except RenameError as error:
            self.status.value = f"Cannot rename: {error}"
            return
        except Exception as error:
            _LOGGER.exception("rename failed")
            self.status.value = f"Rename failed: {error}"
            return
        if touches_files(edits):
            self._changes.make(title, edits)
            return
        edits = [edit for edit in self._notebooks.once(edits) if not is_outside(edit.path)]
        if not edits:
            self.status.value = "Nothing to rename"
            return
        left = self._apply_everywhere(self._notebooks.edit_cells(edits))
        done = rename_summary([edit for edit in edits if edit.path not in left])
        kept = [*left, *(["the lines that start with % or !"] if old and self._notebooks.not_read(old) else [])]
        self.status.value = f"{done}; not in {', '.join(kept)}" if kept else done

    def _tab_menu(self, name: str) -> list[str]:
        return tab_items(name, self.open_files.to_list(), kept=self._kept.is_shown(name))

    def _tab_menu_chosen(self, name: str, label: str) -> None:
        if label == "Close saved":
            self._close_saved()
        elif label == "Close all":
            self._tabs.close_all()
        elif label == "Reopen closed tab":
            self._tabs.reopen()
        elif label == "Move to the other side":
            self._move_tab(name)
        elif label == TAKE_BACK:
            self._kept.take_back_shown(name)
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
        language = self.core.languages.for_path(self._path) if self._path else None
        return editor_items(
            markdown=self._path is not None and _is_markdown(self._path), agents=self.core.agents is not None,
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
        if self._tidy_fixes.chosen(label):
            return
        if label == "Copy":
            node = self.problems.selected
            copy_text(self.problems_source.text_of(node) if node is not None else "")
        elif label == "Copy all":
            copy_text(self.problems_source.text())
        elif label == ASK and self.problems.selected is not None:
            self._failures.ask_about_problems(self.problems_source.text_of(self.problems.selected))

    def _problems_menu_items(self) -> list[str]:
        """On a file's row, "Ask an agent" is about all its problems; the fixes of the problem that is chosen come first."""
        items, chosen = output_items(copy_selection=True, clear=False), self.problems.selected
        fixes = self._tidy_fixes.offered(self.problems_source.fact_of(chosen) if chosen is not None else None)
        rest = [*items, "-", ASK] if self._failures.can_ask and chosen is not None else items
        return [*fixes, "-", *rest] if fixes else rest

    def _apply_edits(self, path: str, edits: list) -> None:
        """An open file is edited in place (one undo step); a closed one is rewritten on disk."""
        source = self._documents.get(path)
        if source is None:  # also a file only the symbol graph reads now
            file = self.core.workspace.root / path
            if not is_ours(self.core.workspace.root, path):
                raise OSError(f"{path} is a link, or not the project's")
            save_text(file, apply_edits(file.read_text(encoding="utf-8"), edits))
            self._kept.saved(path)
            return
        uniform = uniform_ranges(source.text, edits)
        if uniform is None:  # the span the edits changed, replaced as one undo step
            self._replace_text(path, apply_edits(source.text, edits))
        else:
            new_text, ranges = uniform
            with undone_apart(source):
                source.replace_each(ranges, new_text)

    def _replace_text(self, path: str, text: str) -> None:
        """An open file's whole text, in one undo step."""
        source = self._documents[path]
        span = changed_span(source.text, text)
        if span is not None:
            with undone_apart(source):
                source.replace(*span)

    def replace_and_save(self, path: str, text: str) -> None:
        """An agent's new text of an open file."""
        self._replace_text(path, text.replace("\r\n", "\n"))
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
        return list(self._modified)

    def reopen(self) -> bool:
        """Closes the window to open the folder again: agents, plugins and GitHub start with the
        folder. False, and nothing happens, when that would lose edits or end a program."""
        debugging = self.core.debugger.state.status not in ("idle", "ended")
        busy = self._modified or self.core.output.running or debugging or self._consoles.kernel_started or self._terminals.busy or self._notebooks.busy or bool(self._scripts.running())
        if busy or not self.may_reopen:
            return False
        self.reopening = True
        prism.quit()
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
            document.jump_to(int(line), utf16_to_byte(code, self._column_of_message(path, int(line), int(column), code, said)))

    def _refuse_other_computer(self, path: str) -> bool:
        """True, saying so, for a path that a program said: asked for a file, that computer would be told who the user is."""
        if is_network_path(path):
            self.status.value = f"{path} is on another computer: not opened"
            return True
        return False

    def _open_noted_place(self, path: str, line: int) -> None:
        if not self._refuse_other_computer(path):
            self._go_to_line(path, line)

    def _column_of_message(self, path: str, line: int, column: int, code: str, said: str) -> int:
        """The editor's column for one that a compiler gives, in its own count, of the line `code`."""
        found = (
            fact.location.range.start.character
            for fact in self.core.facts.of(path, "diagnostic")
            if fact.location.range.start.line == line and fact.data.get("column") == column
        )
        known = next(found, None)
        return known if known is not None else column_said(said, path, line, column, code)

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
        if path == START_KEY:
            self._start.build(vb)
            return
        if path == TRENDS_KEY:
            self._trends.build(vb)
            return
        if path == MODULES_KEY:
            self._modules.build(vb)
            return
        if path == ASSEMBLY_KEY:
            self._assembly.build(vb)
            return
        if path == WAVES_KEY:
            self._waves.build(vb)
            return
        if path == BLOCKS_KEY:
            self._blocks.build(vb)
            return
        if path == CHIP_KEY:
            self._chip.build(vb)
            return
        if path == PROFILE_KEY:
            self._profile.build(vb)
            return
        if path == WINDOW_KEY:
            self._window_tab.build(vb)
            return
        if path == TIMING_KEY:
            self._timing.build(vb)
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

    def _build_problems(self, vb):
        vb.vstack(
            lambda: (
                vb.tree(self.problems, detail=False, filter=True),
                vb.when_empty(hints.PROBLEMS),
                vb.context_menu(self.problems_menu),
            )
        )

    def _closed_with_held_back(self, layout: dict, places: dict) -> list[str]:
        """The dock would put a panel it is told nothing of among the files. One that the user docked or let float stays."""
        panels = self.core.panels
        for name in panels.held_back:
            if name in places["floating"] or holds(layout, name):
                panels.let_in(name)
        places["auto_hidden"] = [entry for entry in places["auto_hidden"] if entry["name"] not in panels.held_back]
        return [*(name for name in places["closed"] if name not in panels.held_back), *panels.held_back]

    def let_in_panel(self, name: str) -> None:
        """The project has a use for it since the window opened."""
        if name in self.core.panels.held_back:
            self.core.panels.let_in(name)
            self._reopen_panel(name)
            self._menu_bar.refresh()

    def _initial_layout(self) -> tuple[dict, dict]:
        """The saved arrangement and where the other panels went, else the default with none."""
        persist_dir = self.core.persist_dir
        if persist_dir is not None:
            path = persist_dir / "layout.json"
            if path.is_file():
                payload = read_json(path, _MAX_LAYOUT_BYTES, allow_symlink=False)
                # A name the app no longer has (a deleted file, a plugin's panel) just leaves
                # the layout: the dock drops it.
                if (
                    isinstance(payload, dict)
                    and payload.get("version") == _LAYOUT_VERSION
                    and _valid_layout(payload.get("layout"))
                ):
                    self._saved_carets = _valid_carets(payload.get("carets"))
                    self.debug_bar.place = _valid_place(payload.get("debug_bar"))
                    self._saved_current = payload.get("current")
                    places, layout, panels = _saved_places(payload), payload["layout"], self.core.panels
                    for entry in places["auto_hidden"]:  # as high as they were opened, until 0.0.13
                        entry["size"] = max(entry["size"], BOTTOM_SIZE) if entry["side"] == "bottom" and not payload.get("sized") else entry["size"]
                    if not payload.get("tools_apart"):  # saved when a new panel could land among the files
                        layout = panels.out_of_documents(layout)
                    layout = panels.with_documents(layout, self.core.workspace.files(), _START)
                    layout, folded = panels.placed(
                        layout, places["auto_hidden"], {*places["closed"], *places["floating"]}
                    )
                    return layout, {**places, "auto_hidden": folded}
        self._saved_carets, self._saved_current = {}, None
        layout, folded = self.core.panels.default_layout(_START)
        return layout, {**_saved_places({}), "auto_hidden": folded}

    def _saved_files(self) -> list[str]:
        """Those the saved layout shows; the one opened last is the current one."""
        return sorted(set(panel_names(self.layout.value)) & set(self.core.workspace.files()), key=lambda path: path == self._saved_current)

    def _reopen_files(self, paths: list[str]) -> None:
        """So that the saved layout comes back as it was."""
        files = set(self.core.workspace.files())
        for path in paths:
            if path in files:
                self._open(path, recent=False, focus=False)
                if path in self._saved_carets and path in self._documents:
                    self._documents[path].set_caret(*self._saved_carets[path])

    def _save_layout(self) -> None:
        if self.core.persist_dir is not None:
            write_atomic(self.core.persist_dir / "layout.json", self._layout_text())

    def _layout_text(self) -> str:
        return json.dumps(
            {
                "version": _LAYOUT_VERSION,
                "tools_apart": True,
                "sized": True,
                "layout": self.layout.value,
                "auto_hidden": self.layout.auto_hidden,
                "closed": [name for name in self.layout.closed if name not in self.core.panels.held_back],
                "floating": self.layout.floating,
                "auto_open": self.layout.auto_open,
                "places": self.layout.places,
                "current": self.current_file.value,
                "debug_bar": self.debug_bar.place,
                "carets": {path: self._documents[path].caret for path in self.open_files.to_list() if path in self._documents},
            }
        )

    def _tab_title(self, key: str) -> str:
        if is_diagram_key(key) and self._diagram_tabs is not None:
            return self._diagram_tabs.title(key)
        return _tab_title(key, self._library)

    def _retitle(self, key: str) -> None:
        """The dock asks for the titles again when its list changes."""
        names = self.open_files.to_list()
        if key in names:
            self.open_files.set(names.index(key), key)

    def _tab_tooltip(self, key: str) -> str:
        if key in _TOOL_TITLES:
            return _TOOL_TITLES[key]
        if any(
            is_one(key) for is_one in (is_page_key, is_value_key, is_diagram_key, is_review_key, is_github_key, is_pull_key, is_run_key, is_release_key)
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

    def _open(self, path: str, *, recent: bool = True, focus: bool = True) -> None:
        """`focus`: the user asked for it, so the keyboard goes to its text."""
        if self._is_library(path):
            self._open_library(path)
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
        self._refresh_problems()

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
        if not library:
            self._folded.fold_again(source, path)
        name = self._names[path] = OpenName(path)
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
        source.observe_follow(lambda at: self._post(lambda: self._followed(name.path, at)))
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
        self._imports.taken(path, item, lambda: self._documents[path].text, lambda edits: self._apply_edits(path, edits))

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
        if prism.has_markdown and (_is_markdown(path) or is_rst(path)):
            self._rendered[path] = self.new_document("")
            self._rendered[path].set_link_click(functools.partial(self._follow_in_page, path))
            self._render(path)
        self._refresh_marks(path)
        self._git.opened(path)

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
        self._refresh_problems()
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
        names = self._without_diagram_tabs(names) - _TOOL_TITLES.keys()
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
        self._post(functools.partial(self._note_edit, path))  # the caret moves once the edit is told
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
            self._apply_edits(path, edits)

    def _write(self, path: str, by_user: bool = True) -> None:
        if self._notebooks.has(path):
            self._notebooks.write(path)
            return
        save_text(self.core.workspace.root / path, self._documents[path].text)
        self._bookmarks.saved(path)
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
        self._start.project.refresh()
        self._git.refresh()

    def _facts_changed(self, path: str) -> None:
        with self._facts_lock:
            first = not self._facts_waiting
            self._facts_waiting[path] = None
        if first:
            self._post(self._apply_facts_changes)

    def _apply_facts_changes(self) -> None:
        """A part of the files at a time: the window answers between two."""
        with self._facts_lock:
            paths = list(itertools.islice(self._facts_waiting, _FACTS_AT_ONCE))
            for path in paths:
                del self._facts_waiting[path]
            more = bool(self._facts_waiting)
        try:
            self._show_facts(paths)
        finally:
            if more:
                self._post(self._apply_facts_changes)

    def _show_facts(self, paths: list[str]) -> None:
        for path in paths:
            self._refresh_marks(path)
        found = self.core.facts.of_files(paths, "diagnostic")
        before = self.problems_source.errors(paths)
        self.problems_source.set_files(found)
        self._news.problems_changed(before, self.problems_source.errors(paths), self._path)
        self._show_problems()
        self._unbuilt.look()
        ran = self.core.facts.of_files(paths, coverage_model.KIND)
        if any([self.tree_source.set_coverage(path, coverage_model.counts(facts)) for path, facts in ran.items()]):
            self.files.refresh()

    def _refresh_marks(self, path: str) -> None:
        document = self._documents.get(path)
        if document is not None:
            self.show_marks(path)
            self._look_again(path)
            self._outline.problems_told(path)
            self._show_coverage(path, document)

    def show_marks(self, path: str) -> None:
        """Under an open file's words: what is misspelt, then its problems, that show where both are."""
        document = self._documents[path]
        text = document.text
        document.set_marks([*self._spelling.marks(path, text), *marks_of(text, self.core.facts.of(path, "diagnostic"))])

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
        if not is_complete(folder):
            self._update_syntax(asked=False)

    def _update_syntax(self, *, asked: bool = True) -> None:
        """`asked`: the user wants to hear of it; at start it is no news. One that runs already answers both."""
        self._syntax_asked = self._syntax_asked or asked
        if not prism.has_syntax or self._syntax_downloads:
            return
        self._syntax_downloads = True
        folder = default_folder()
        self.status.value = "Downloading syntax definitions\u2026"
        threading.Thread(
            target=self._fetch_syntax, args=(folder,), name="candide-syntax", daemon=True
        ).start()

    def _fetch_syntax(self, folder: pathlib.Path) -> None:
        """On a background thread. A daemon thread, so closing Candide never waits for it."""
        try:
            download(folder)
        except DownloadError as error:
            _LOGGER.warning("syntax definitions offline: %s", error)
        except Exception:
            _LOGGER.exception("syntax definitions failed")
        self._post(lambda: self._syntax_downloaded(folder))

    def _syntax_downloaded(self, folder: pathlib.Path) -> None:
        asked, self._syntax_asked, self._syntax_downloads = self._syntax_asked, False, False
        self._syntax_ready(folder, asked)

    def _syntax_ready(self, folder: pathlib.Path, asked: bool = False) -> None:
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
        """News, that goes by itself: what is still wrong is in Set Up Tools."""
        self.server.value = message
        self._news_leaves.cancel()
        self._news_leaves = threading.Timer(NEWS_SECONDS, lambda: self._post(lambda: setattr(self.server, "value", "")))
        self._news_leaves.daemon = True
        self._news_leaves.start()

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

    def _refresh_problems(self) -> None:
        """The open file changed: its problems come first."""
        self.problems_source.set_current(self._path)
        self._show_problems()

    def _show_problems(self) -> None:
        new = [node for node in self.problems_source.files() if node not in self._problem_files]
        self._problem_files.update(new)  # unfolded, once
        self.problems.expand_all(new)  # reads the rows again, new ones or not
        self.problem_count.value = count_text(self.problems_source.all())

    def _go_to_line(self, path: str, line: int, *, focus: bool = True) -> None:
        self._open(path, focus=focus)
        document = self._documents.get(path)
        if document is not None:
            document.jump_to(line, 0)
        elif self._notebooks.has(path):
            self._notebooks.go_to_line(path, line)

    def _problem_place(self) -> tuple[str, int, int, int]:
        here = self._caret_location()
        if here is None:
            return self._notebooks.place() or ("", 0, -1, 0)
        return here.path, 0, here.range.start.line, here.range.start.character

    def _step_problem(self, forward: bool) -> None:
        fact = self.problems_source.step(self._problem_place(), forward)
        if fact is None:
            self.status.value = "No problem to go to"
            return
        self._open_problem(fact)
        self.status.value = fact.message.partition("\n")[0]

    def _open_problem(self, fact) -> None:
        path, start = fact.location.path, fact.location.range.start
        if self._refuse_other_computer(path):
            return
        self._open(path)
        if (cell := cell_of(fact)) is not None:
            self._notebooks.go_to_cell(path, cell - 1, start.line, start.character)
            return
        document = self._documents.get(path)
        if document is not None:
            document.jump_to(start.line, utf16_to_byte(line_of(document.text, start.line), start.character))

    def _caret_moved(self, path: str) -> None:
        self._show_caret(path)
        if path == self._path and path not in self._library:
            self._post(lambda: self._look_at_caret(path))  # once the edit that moved it is told

    def _look_at_caret(self, path: str) -> None:
        if path == self._path and path in self._documents and not self._neovim.offers_words(path):
            self._place.moved(path, self._documents[path], names=not self._neovim.lights_names(path))

    def _say_call(self) -> None:
        document = self._documents.get(self._path)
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


def _valid_place(said: object) -> tuple[float, float]:
    """Of the bar over the code; the file could be anyone's."""
    if isinstance(said, list) and len(said) == 2 and all(type(part) in (int, float) and 0 <= part <= 1 for part in said):
        return said[0], said[1]
    return 0.5, 0.0


def _is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))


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


def build_window(core: Core, initial=None) -> prism.Model:
    source = FileTree(core.workspace.root, core.workspace.files(), core.workspace.folders())
    stack = CallStackSource(core.debugger, core.post, lambda: None)
    variables = VariablesSource(core.debugger, core.post, lambda: None)
    watches = WatchesSource(core.debugger, core.post, lambda: None)
    exceptions = ExceptionFiltersSource(core.exception_filters, lambda: None)
    more_source = MoreSource()
    outline_source = OutlineSource()
    window_source = WidgetSource()
    options, targets, dependencies, libraries, changes, wraps = OptionsTable(), TargetsTree(), Rows(), Rows(), ChangeRows(), Items()
    setup_choices = OptionsTable()
    package_rows = PackageTable()
    variable_rows = VariableTable()
    commits, commit_files = LogTable(), ChangedFiles()
    used = ProgramTable()
    trends = TrendRows()
    timed = FunctionRows()
    times_taken = TimingRows()
    parts, steps, uses = part_rows(), step_rows(), use_rows()
    signals = SignalTree()
    matrix = MatrixRows()
    folded = MoreSource()
    module_uses = HitsTree()
    test_tree = TestsTree()
    herdr_tree = HerdrTree()
    github = GitHubRows()
    problem_tree = ProblemsTree()
    hits_tree = HitsTree()
    review_files = ReviewFiles()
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
        start_title = prism.label(core.workspace.root.name, heading=True)
        start_button = prism.button(panel_icons.START, primary=False, tooltip="Start page: what the project has, what to do in it, the last files")
        np_list_popup = prism.popup(modal=True, width=520)
        np_list_title = prism.label("New Project", heading=True)
        np_list = prism.list_field([])
        np_source = prism.text_field("", placeholder=OTHER_PLACEHOLDER)
        np_next = prism.button("Next")
        np_form_popup = prism.popup(modal=True, width=560)
        np_form_title = prism.label("", heading=True)
        np_notice = prism.label("")
        np_dest = prism.text_field("", placeholder="Destination folder")
        np_message = prism.label("", wrap=True)
        np_ok = prism.field(True)
        np_idle = prism.field(True)
        np_list_message = prism.label("", wrap=True)
        np_list_has_message = prism.field(False)
        np_create = prism.button("Create")
        np_cancel = prism.button("Cancel", primary=False)
        np_trust_popup = prism.popup(modal=True, width=480)
        np_trust_text = prism.label(trust_question("this template"), wrap=True)
        np_trust_yes = prism.button("Trust")
        np_trust_no = prism.button("Cancel", primary=False)
        files = prism.tree_field(source)
        symbol_more_source = more_source
        symbol_more = prism.tree_field(more_source)
        ol_source = outline_source
        ol_tree = prism.tree_field(outline_source)
        ol_note = prism.label("")  # when nothing is listed
        symbol_diagram = prism.Diagram()
        symbol_list_shown = prism.field(False)
        # MenuBar fills them, and shows those with something in them.
        file_menu = prism.menu("&File", [])
        file_menu_there = prism.field(False)
        edit_menu = prism.menu("&Edit", [])
        edit_menu_there = prism.field(False)
        view_menu = prism.menu("&View", [])
        view_menu_there = prism.field(False)
        go_menu = prism.menu("&Go", [])
        go_menu_there = prism.field(False)
        build_menu = prism.menu("&Build", [])
        build_menu_there = prism.field(False)
        run_menu = prism.menu("&Run", [])
        run_menu_there = prism.field(False)
        cells_menu = prism.menu("&Cells", [])
        cells_menu_there = prism.field(False)
        notebook_cell_menu = prism.context_menu(notebook_items())
        debug_menu = prism.menu("&Debug", [])
        debug_menu_there = prism.field(False)
        git_menu = prism.menu("G&it", [])
        git_menu_there = prism.field(False)
        keys_menu = prism.menu("My Keys", menus.command_items(keys))
        has_own_keys = prism.field(bool(menus.command_items(keys)))
        st_popup = prism.popup(modal=True, width=660, near_top=True)  # its tabs stay under the mouse
        st_title = prism.label("Settings", heading=True)
        st_language = prism.choice([])
        st_server = prism.choice([])
        st_formatter = prism.choice([])
        st_theme = prism.choice(list(THEMES.values()))
        st_zoom = prism.choice([f"{zoom}%" for zoom in ZOOMS])
        st_font = prism.choice([OWN_FONT])
        st_shell = prism.choice([OWN_SHELL])
        st_wrap = prism.choice(list(WRAPS.values()))
        st_tab_size = prism.choice([])
        st_build_jobs = prism.choice([])
        st_build_jobs_here = prism.choice([])
        st_memory_alert_percent = prism.choice([])
        st_cpu_alert_minutes = prism.choice([])
        st_keymap = prism.choice(list(KEYMAPS.values()))
        st_format = prism.checkbox(False, "Format on save, in every language")
        st_organize_imports = prism.checkbox(False, "Organize imports on save, in every language")
        st_close_pairs = prism.checkbox(True, "Close brackets and quotes")
        st_code_hints = prism.checkbox(False, "Show types and names of arguments within the code")
        st_python_types = prism.checkbox(
            False, "Report the type errors of every Python project",
            tooltip="Without this, only those of a project that sets up a type checker (pyright, mypy, ty…); in the others, what is surely wrong",
        )
        st_spelling = prism.checkbox(False, "Underline misspelt words", tooltip="Found by typos, which knows the usual mistakes of English. Quick Fix corrects one")
        st_kept_headers = prism.checkbox(True, "Keep the namespace, the class and the function one reads at the top")
        st_indent_guides = prism.checkbox(True, "Show the steps of the indentation as thin lines")
        st_neovim = prism.checkbox(False, "Neovim keys: your own Neovim edits the text", tooltip="With its configuration, in the folders you trust. Needs nvim")
        st_web_pictures = prism.checkbox(True, "Pictures from the web in Markdown pages", tooltip="Of the folders you trust. On GitHub's pages, those GitHub hosts")
        st_notify_label = prism.label("When I am in another program, notify me of")
        st_notify_agents = prism.checkbox(True, "Agents")
        st_notify_runs = prism.checkbox(True, "Builds, tests and programs")
        st_notify_github = prism.checkbox(True, "GitHub")
        st_notify_monitor = prism.checkbox(True, "Programs using too much")
        st_keys_source = keys_table
        st_keys = prism.table_field(keys_table)
        st_note = prism.label("", wrap=True)  # what is wrong
        st_keys_hint = prism.label(KEYS_HINT, wrap=True)
        st_page = prism.tabs()
        st_suggestions = prism.checkbox(False, "Suggest what comes next while I type: greyed at the caret, Tab takes it")
        st_ai_url = prism.text_field("", placeholder="http://localhost:8080/v1")
        st_ai_model = prism.text_field("", placeholder="The first it has")
        st_ai_key_variable = prism.text_field("", placeholder="None", tooltip="The name of an environment variable, not the key itself: the settings are a plain file")
        st_ai_certificate = prism.text_field("", placeholder="The system's own", tooltip="A file, for a server whose certificate the system does not know")
        st_ai_said = prism.label("", wrap=True)
        st_ai_try = prism.button("Save and Try")
        st_ai_hint = prism.label(
            "llama.cpp, Ollama, vLLM or another server that speaks as OpenAI's, with a model made for code. The text around the caret is sent there "
            "and nowhere else; that of keys, of files such as .env and of what git ignores, never. A model of 1 to 7 billion parameters on this machine is quick enough.",
            wrap=True,
        )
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
        debug_vars_menu = prism.context_menu([])
        watches_menu = prism.context_menu([])
        debug_console_lines = prism.document()
        debug_console_input = prism.text_field("", placeholder="Evaluate in the selected frame")
        debug_paused = prism.field(False)
        debug_running = prism.field(False)
        debugging = prism.field(False)  # paused or running
        debug_bar = prism.floating_bar(shown=False)
        debug_continue = prism.button(icons.debug_continue, primary=False, flat=True)
        debug_pause = prism.button(icons.debug_pause, primary=False, flat=True)
        debug_step_over = prism.button(icons.debug_step_over, primary=False, flat=True)
        debug_step_into = prism.button(icons.debug_step_into, primary=False, flat=True)
        debug_step_out = prism.button(icons.debug_step_out, primary=False, flat=True)
        debug_restart = prism.button(icons.debug_restart, primary=False, flat=True)
        debug_stop = prism.button(icons.debug_stop, primary=False, flat=True)
        build_lines = prism.document()
        wraps_lines = prism.document()
        run_lines = prism.document()
        meson_targets_menu = prism.context_menu([])
        meson_where = prism.choice([], placeholder="Build folder", tooltip="The build folder that is built, run and tested")
        meson_has_folders = prism.field(False)
        meson_build = prism.button(panel_icons.MESON, primary=False, flat=True, tooltip="Build")
        meson_more = prism.menu(icons.ellipsis, more_items(build_system(core)), tooltip="More about the build folder")
        meson_folder = prism.label("", wrap=True)
        meson_missing = prism.field(False)
        meson_untrusted = prism.field(False)
        meson_trust = prism.button("Trust This Folder\u2026")
        meson_setup = prism.button("Set Up a Build Folder\u2026")
        meson_tabs = prism.tabs()
        meson_options_source = options
        meson_options = prism.table_field(options)
        meson_option = prism.label("", wrap=True)  # what the selected one is for
        meson_option_show = prism.field(False)
        meson_has_changes = prism.field(False)
        meson_changes = prism.label("")
        meson_undo = prism.button("Undo", primary=False)
        meson_apply = prism.button("Apply")
        meson_libraries_source = libraries
        meson_libraries = prism.tree_field(libraries)
        meson_targets_source = targets
        meson_targets = prism.tree_field(targets)
        cmake_dependencies_source = dependencies
        cmake_dependencies = prism.tree_field(dependencies)
        cmake_dependencies_none = prism.label("")
        wraps_rows_source = wraps
        wraps_rows = prism.tree_field(wraps)
        wraps_none = prism.label("")
        wraps_status = prism.button("Status")
        wraps_update = prism.button("Update")
        wraps_update_all = prism.button("Update all")
        wraps_restore = prism.button("Restore")
        wraps_redownload = prism.button("Redownload")
        wraps_query = prism.text_field("", placeholder="WrapDB name")
        wraps_add = prism.button("Add\u2026")
        wraps_confirm = prism.popup(modal=True, width=480)
        wraps_question = prism.label(REDOWNLOAD_QUESTION, wrap=True)
        wraps_yes = prism.button("Redownload")
        wraps_no = prism.button("Cancel", primary=False)
        mm_back = prism.button("Back", primary=False)
        mm_up = prism.button("Up", primary=False)
        mm_can_back = prism.field(False)
        mm_can_up = prism.field(False)
        mm_folder = prism.label("")
        mm_view = prism.choice(VIEWS, default=VIEWS[0])
        mm_outside = prism.checkbox(True, "With what is outside")
        mm_note = prism.label("", wrap=True)
        mm_diagram = prism.Diagram()
        mm_drawn = prism.field(True)
        mm_rows = matrix
        mm_matrix = prism.table_field(matrix)
        mm_as_matrix = prism.field(False)
        mm_more_source = folded
        mm_more = prism.tree_field(folded)
        mm_listed = prism.field(False)
        mm_uses_source = module_uses
        mm_uses = prism.tree_field(module_uses)
        mm_uses_there = prism.field(False)
        mm_uses_said = prism.label("", wrap=True)
        mm_uses_close = prism.button("Close", primary=False)
        wv_source = signals
        wv_signals = prism.tree_field(signals)
        wv_menu = prism.context_menu(["Go to Code"])
        wv_row_menu = prism.context_menu([])
        wv_plot = prism.plot_field()
        wv_run = prism.button("Simulate", primary=False, tooltip="Run the test bench again")
        wv_open = prism.button("No waves \u25be", primary=False, tooltip="Other waves: the simulations, and the files that were opened")
        wv_against = prism.button("Compare \u25be", primary=False, tooltip="Other waves below these, as those of the run before: what differs is red")
        wv_further = prism.button("\u2212", primary=False, tooltip="Zoom out")
        wv_closer = prism.button("+", primary=False, tooltip="Zoom in")
        wv_fit = prism.button("Fit", primary=False, tooltip="The whole simulation")
        wv_before = prism.button("\u25c0", primary=False, tooltip="The selected signal's change before")
        wv_after = prism.button("\u25b6", primary=False, tooltip="The selected signal's next change")
        wv_radix = prism.choice(["names", "hex", "dec", "signed", "bin", "oct", "ascii"], default="hex", tooltip="How the selected signal's values are written")
        wv_note = prism.label("", tooltip=WAVES_HOW)
        bl_back = prism.button("Back", primary=False)
        bl_code = prism.button("Code", primary=False, tooltip="The chosen box in the code")
        bl_waves = prism.button("Waves", primary=False, tooltip="The chosen wire, or port, in the last simulation's waves")
        bl_again = prism.button("Read Again", primary=False, tooltip="Reads the design again; one in Python is run for it")
        bl_filter = prism.text_field("", placeholder="Filter", tooltip="Boxes, registers and wires with these letters in their name, and what is beside them")
        bl_has_system = prism.field(False)
        bl_system = prism.checkbox(True, "System", tooltip="The processor, its memories and peripherals with their addresses; off: the top module, box by box")
        bl_path = prism.label("", tooltip="Double-click a module to go in")
        bl_note = prism.label("")
        bl_needs_tool = prism.field(False)
        bl_setup = prism.button("Set Up Tools\u2026", primary=False, tooltip="What is missing, and how to get it")
        bl_diagram = prism.Diagram()
        ch_code = prism.button("Code", primary=False, tooltip="The chosen cell in the code")
        ch_all = prism.button("All Modules", primary=False, tooltip="Every cell in the colour of its module")
        ch_path = prism.checkbox(True, "Slowest path")
        ch_title = prism.label("", tooltip=CHIP_HOW)
        ch_note = prism.label("", wrap=True)
        ch_has_note = prism.field(False)
        ch_plot = prism.plot_field()
        ch_menu = prism.context_menu([])
        ch_list = prism.tabs()
        ch_parts_source = parts
        ch_parts = prism.table_field(parts)
        ch_steps_source = steps
        ch_steps = prism.table_field(steps)
        ch_which = prism.choice([], tooltip="A path of each clock, nearest to its limit first, then those between clocks and to the pins")
        ch_has_paths = prism.field(False)
        ch_uses_source = uses
        ch_uses = prism.table_field(uses)
        ti_title = prism.label("", tooltip=TIMING_HOW)
        ti_beside = prism.label("Compared with")
        ti_before = prism.choice([], tooltip="A time measured before: the last one, or one at another commit")
        ti_again = prism.button("Time Again", primary=False)
        ti_said = prism.label("", wrap=True)
        ti_has_said = prism.field(False)
        ti_there = prism.field(False)
        ti_rows_source = times_taken
        ti_rows = prism.table_field(times_taken)
        wn_title = prism.label("", tooltip="Click a widget: its code. Wheel: zoom, drag: move, double click: real size")
        wn_each_save = prism.checkbox(True, "After each save", tooltip="Builds and draws it again when a file of the project is saved")
        wn_again = prism.button("Redraw", primary=False)
        wn_size = prism.choice(list(_WINDOW_SIZES), next(iter(_WINDOW_SIZES)), tooltip="As the window would be that large; its program is not changed")
        wn_theme = prism.choice(list(_WINDOW_THEMES), next(iter(_WINDOW_THEMES)), tooltip="With PRISM's light or dark theme in place of its own")
        wn_source = window_source
        wn_tree = prism.tree_field(window_source)
        wn_parts = prism.checkbox(False, "Widgets", tooltip="The widgets of the window, one inside the other. A double click: its code")
        wn_said = prism.label("", wrap=True)
        wn_has_said = prism.field(False)
        wn_there = prism.field(False)
        wn_picture = prism.image_view()
        pf_title = prism.label("", wrap=True, tooltip=PROFILE_HOW)
        pf_ask = prism.button("Ask an agent\u2026", primary=False, tooltip="Shows what it will be told first")
        pf_can_ask = prism.field(False)
        pf_there = prism.field(False)
        pf_chosen = prism.label("")
        pf_open = prism.link("Open its code")
        pf_has_chosen = prism.field(False)
        pf_plot = prism.plot_field()
        pf_has_when, pf_by_time = prism.field(False), prism.field(False)
        pf_when = prism.link("When each step ran")
        pf_how_long = prism.link("Where the time went")
        pf_by = prism.choice(
            [BY_FUNCTION],
            default=BY_FUNCTION,
            tooltip="Each function, each line of the project with what it calls elsewhere, or each thread with how long it waited",
        )
        pf_has_lines = prism.field(False)
        pf_counts = prism.label("", wrap=True, tooltip=PROFILE_COUNTED)
        pf_has_counts = prism.field(False)
        pf_rows_source = timed
        pf_rows = prism.table_field(timed)
        tr_chart = prism.choice([], placeholder="Chart")
        tr_back = prism.button("Back", primary=False)
        tr_title = prism.label("")
        tr_note = prism.label("", wrap=True)
        tr_in_detail = prism.field(False)
        mo_source = used
        mo_rows = prism.table_field(used)
        mo_menu = prism.context_menu([])
        mo_title = prism.label("")
        mo_one = prism.field(False)
        mo_all = prism.button("Show all together", primary=False)
        mo_machine = prism.label("")
        mo_cpu = prism.plot_field()
        mo_memory = prism.plot_field()
        tr_has_plot = prism.field(False)
        tr_plot = prism.plot_field()
        tr_rows_source = trends
        tr_rows = prism.table_field(trends)
        setup_popup = prism.popup(modal=True, width=620)
        setup_title = prism.label("New build folder")
        setup_by_meson = prism.field(True)
        setup_name = prism.text_field(
            f"build-{BUILDTYPES[0]}", placeholder="Folder name"
        )
        setup_has_sources = prism.field(False)  # several folders of the project can be set up
        setup_source = prism.choice([], tooltip="The folder to set up: each has a project of its own")
        setup_buildtype = prism.choice(BUILDTYPES, default=BUILDTYPES[0])
        setup_has_presets = prism.field(False)
        setup_by_hand = prism.field(True)  # no preset is chosen
        setup_preset = prism.choice([], placeholder="No preset", tooltip="What the project prepared: it says the folder and the options")
        setup_has_native = prism.field(False)
        setup_has_cross = prism.field(False)
        setup_has_options = prism.field(False)
        setup_said = prism.label("")
        setup_table_source = setup_choices
        setup_table = prism.table_field(setup_choices)
        setup_native_title = prism.label("Compilers of this computer (native files)")
        setup_native = prism.list_field([])
        setup_add_native = prism.choice([], placeholder="The usual ones")
        setup_template = prism.button("New from template", primary=False)
        setup_cross_title = prism.label("Cross files")
        setup_cross = prism.list_field([])
        setup_add_cross = prism.choice([], placeholder="This computer")
        setup_options = prism.text_field(
            "", placeholder="More options: name=value name=value"
        )
        setup_go = prism.button("Set up")
        setup_cancel = prism.button("Cancel", primary=False)
        rename_popup = prism.popup(modal=True, width=400)
        breakpoint_popup = prism.popup(modal=True, width=480)
        breakpoint_title = prism.label("")
        breakpoint_text = prism.text_field("", placeholder="Empty clears")
        value_popup = prism.popup(modal=True, width=480)
        value_title = prism.label("")
        value_text = prism.text_field("", placeholder="A new value, as the language of the program writes it")
        rename_title = prism.label("")
        rename_name = prism.text_field("", placeholder="New name")
        quick_open = prism.popup(modal=True, width=640, height=420, near_top=True)  # it stays in place while one types
        quick_query = prism.text_field("", placeholder="Type to find")
        quick_hint = prism.label("", wrap=True)
        quick_results = prism.list_field([])
        quick_menu = prism.context_menu([])
        status = prism.label("")
        server = prism.label("")
        fl_build = prism.field(False)
        fl_build_text = prism.label("")
        fl_build_ask = prism.button("Ask an agent\u2026", primary=False, tooltip="Shows what it will be told first")
        fl_build_lacks = prism.field(False)  # a library, and the command that gets it is known
        fl_build_named = prism.field(False)  # a file names the compiler that is not there
        fl_build_file = prism.button("", primary=False, tooltip="Where the compiler is said to be")
        fl_build_c = prism.field(False)  # its C is older than what the compiler takes by default
        fl_build_allow = prism.button("", primary=False, tooltip="Sets the options of this build folder, and builds again")
        fl_build_old = prism.field(False)  # it failed in a library that can be updated
        fl_build_update = prism.button("Update It and Build", primary=False, tooltip="Takes the newest one of WrapDB, configures and builds again")
        fl_build_get = prism.button("Type It in a Terminal", primary=False, tooltip="You read the command there, and Enter runs it")
        fl_run = prism.field(False)
        fl_run_text = prism.label("")
        fl_run_ask = prism.button("Ask an agent\u2026", primary=False, tooltip="Shows what it will be told first")
        fl_run_lacks = prism.field(False)  # what starts it is not there, and the command that gets it is known
        fl_run_get = prism.button("Type It in a Terminal", primary=False, tooltip="You read the command there, and Enter runs it")
        fl_run_program = prism.field(False)  # it can be debugged
        fl_run_debug = prism.button("Debug It", primary=False, tooltip="Runs it again, stops where it fails and shows the variables there")
        fl_tests = prism.field(False)
        fl_tests_text = prism.label("")
        fl_tests_ask = prism.button("Ask an agent\u2026", primary=False, tooltip="Shows what it will be told first")
        su_popup = prism.popup(modal=True, width=800)
        su_title = prism.label("What this project and Candide use", heading=True)
        su_note = prism.label("")
        su_rows = prism.list_field([])
        su_refused = prism.field(False)
        su_offers = prism.button("Offer again what I refused", primary=False, tooltip="The offers above the files refused for this project")
        su_again = prism.button("Look again", primary=False)
        su_close = prism.button("Close")
        of_there = prism.field(False)
        of_text = prism.label("", wrap=True)
        of_yes = prism.button("", primary=False)
        of_no = prism.button("Not for this project", primary=False)
        bo_title = prism.label("")
        bo_plugged = prism.label("")
        bo_note = prism.label("", wrap=True)
        bo_build = prism.button("Build", primary=False, tooltip="Build for the board")
        bo_load = prism.button("Load", primary=False, tooltip="Build, and run it on the board")
        bo_flash = prism.button("Write to Flash\u2026", primary=False, tooltip="Build, and keep it in the board for its next starts")
        bo_choose = prism.button("Board\u2026", primary=False, tooltip="Say which board the project is for")
        bo_choice = prism.field(False)  # the user may say it
        bo_builds = prism.field(False)
        bo_loads = prism.field(False)
        bo_flashes = prism.field(False)
        bo_port = prism.choice([])
        bo_speed = prism.choice([str(speed) for speed in SPEEDS], default="115200", tooltip="Bauds of the serial port")
        bo_listen = prism.button("Open", primary=False, tooltip="Show what the board writes on its serial port")
        bo_lines = prism.document()
        bo_numbers = prism.field(False)  # the board writes some
        bo_curves = prism.button("Curves", checked=False, primary=False, tooltip="Draw the numbers the board writes, such as temperature:21.3,humidity:40")
        bo_drawn = prism.field(False)
        bo_plot = prism.plot_field()
        bo_menu = prism.context_menu(output_items(copy_selection=True, clear=True))
        bo_state = prism.label("", wrap=True)
        bo_unfinished = prism.label("")
        bo_ending = prism.button("", primary=False, tooltip="What follows the line that is sent: CR, LF, both or nothing. A click takes the next one")
        bo_line = prism.text_field("", placeholder="Send a line to the board")
        me_source = variable_rows
        me_rows = prism.table_field(variable_rows)
        me_menu = prism.context_menu([])
        me_said = prism.label("")
        pk_source = package_rows
        pk_rows = prism.table_field(package_rows)
        pk_menu = prism.context_menu([])
        pk_environment = prism.label("")
        pk_change = prism.button("Make it again\u2026", primary=False)
        pk_choose = prism.button("Choose\u2026", primary=False, tooltip="Use another environment for this project")
        pk_name = prism.text_field("", placeholder="Add a package: numpy, or numpy>=2")
        pk_place = prism.choice([THE_PROJECT])
        pk_places = prism.field(False)
        pk_add = prism.button("Add")
        pk_newer = prism.button("Look for newer versions", primary=False)
        pk_said = prism.label("", wrap=True)
        pk_idle = prism.field(True)
        has_unsaved = prism.field(False)
        unsaved = prism.button("", primary=False, tooltip="Files with edits that are not on the disk yet: click to save them all")
        nv_there = prism.field(False)
        nv_mode = prism.label("", tooltip="The mode of Neovim, which has the editors' keys")
        py_there = prism.field(False)
        py_state = prism.button("", primary=False, tooltip="The project's Python environment: make it, or make it again")
        pk_popup = prism.popup(modal=True, width=860, height=480, near_top=True)
        pk_title = prism.label("", heading=True)
        pk_close = prism.button("Close", primary=False)
        pk_go = prism.button("Go There")
        sn_popup = prism.popup(modal=True, width=640)
        sn_name = prism.text_field("", placeholder="What you type to have it: main")
        sn_language = prism.choice([])
        sn_text = prism.text_area("", rows=8, max_rows=20, mono=True, placeholder="for ${1:x} in ${2:xs}:\n\t$0")
        sn_note = prism.label("", wrap=True)
        sn_ready = prism.field(False)
        sn_cancel = prism.button("Cancel", primary=False)
        sn_save = prism.button("Save")
        oc_popup = prism.popup(modal=True, width=640)
        oc_name = prism.text_field("", placeholder="docs")
        oc_line = prism.text_field("", placeholder="As in your shell: make html && ls {file}", tooltip="{file}: the shown file; {project}: the project's folder")
        oc_folder = prism.text_field("", placeholder="The project's")
        oc_terminal = prism.checkbox(False, "Run it in the Terminal panel, for a program that asks for something")
        oc_note = prism.label("", wrap=True)
        oc_ready = prism.field(False)
        oc_cancel = prism.button("Cancel", primary=False)
        oc_save = prism.button("Save", primary=False)
        oc_run = prism.button("Save and Run")
        ro_popup = prism.popup(modal=True, width=640)
        ro_program = prism.choice([])
        ro_arguments = prism.text_field("", placeholder="As in a shell: --fast \"two words\" {file}", tooltip="{file}: the shown file; {project}: the project's folder")
        ro_variables = prism.text_field("", placeholder="LOG=debug DATA=/tmp/data")
        ro_folder = prism.text_field("", placeholder="Its own: the project's for a file, the build's for a target")
        ro_terminal = prism.checkbox(False, "Run it in the Terminal panel, for a program that asks for something")
        ro_before = prism.choice([])
        ro_has_before = prism.field(False)
        ro_note = prism.label("", wrap=True)
        ro_ready = prism.field(True)
        ro_cancel = prism.button("Cancel", primary=False)
        ro_save = prism.button("Save", primary=False)
        ro_run = prism.button("Save and Run")
        py_popup = prism.popup(modal=True, width=640)
        py_title = prism.label("", wrap=True)
        py_version = prism.text_field("", placeholder="The one the project asks for, or a version: 3.13")
        py_with = prism.text_field("", placeholder="Nothing more")
        py_choices = prism.label("", wrap=True)
        py_itself = prism.checkbox(True, "The project itself, so that your changes count at once")
        py_commands = prism.text_area("", rows=3, max_rows=8, read_only=True, mono=True)
        py_no_uv = prism.field(False)
        py_uv_text = prism.label("With uv it is much faster, and any version of Python can be asked for.", wrap=True)
        py_get_uv = prism.button("Get uv\u2026", primary=False)
        py_ready = prism.field(True)
        py_cancel = prism.button("Cancel", primary=False)
        py_go = prism.button("Create")
        log_table = commits
        log_rows = prism.table_field(commits)
        log_query = prism.text_field("", placeholder="Search: message, author, branch, hash, or 2025-11")
        log_note = prism.label("")
        log_menu = prism.context_menu([])
        log_text = prism.document()
        log_files_source = commit_files
        log_files = prism.tree_field(commit_files)
        log_title = prism.label("")
        log_churn = prism.label("", wrap=True)
        log_one_file = prism.field(False)
        log_all = prism.button("All commits", primary=False, tooltip="Back to the commits of every branch")
        log_times = prism.plot_field()
        log_until = prism.label("")
        log_jumped = prism.field(False)
        log_newest = prism.button("Newest", primary=False)
        log_branch_popup = prism.popup(modal=True, width=400)
        log_branch_title = prism.label("")
        log_branch_name = prism.text_field("", placeholder="Name")
        cm_popup = prism.popup(modal=True, width=560)
        cm_title = prism.label("")
        cm_message = prism.text_area("", rows=5, max_rows=16, mono=False, placeholder="Commit message", tooltip="Ctrl+Enter keeps it")
        cm_note = prism.label("")
        cm_no = prism.button("Cancel", primary=False)
        cm_yes = prism.button("Change")
        git_kind = prism.tabs()
        git_branch = prism.label("")
        git_branches = prism.button("", primary=False, tooltip="Switch to another branch, or make one")
        git_message = prism.text_area("", rows=1, max_rows=10, mono=False, placeholder="Commit message", tooltip="Ctrl+Enter commits")
        git_commit = prism.button("Commit", primary=False)
        git_fetch = prism.button(FETCH, primary=False, tooltip="Fetch")
        git_pull = prism.button(PULL, primary=False, tooltip="Pull")
        git_push = prism.button(PUSH, primary=False, tooltip="Push")
        git_more = prism.menu(MORE, [], tooltip="More")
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
        gh_kind = prism.tabs()
        gh_mine = prism.checkbox(False, "Mine", tooltip="Only what you wrote or are assigned to")
        gh_refresh = prism.button(FETCH, primary=False, tooltip="Read the lists again")
        gh_new = prism.button("+", primary=False, tooltip="New issue…")
        gh_new_pull = prism.button("+", primary=False, tooltip="New pull request, from the branch checked out…")
        gh_menu = prism.context_menu([])
        gh_note = prism.label("")
        gh_note_show = prism.field(False)
        gh_not_ready = prism.field(False)
        gh_ready = prism.field(True)  # the other way round
        gh_setup = prism.button("Set up\u2026", primary=False, tooltip="What is missing, and how to get it")
        gh_rows_source = github
        gh_rows = prism.tree_field(github)
        gh_popup = prism.popup(modal=True, width=640)
        gh_title = prism.text_field("", placeholder="Title")
        gh_body = prism.text_area("", rows=8, placeholder="Description")
        gh_create = prism.button("Create")
        gh_cancel = prism.button("Cancel", primary=False)
        pv_title = prism.label("")
        pv_seen = prism.label("")
        pv_agent = prism.button("Ask an agent", primary=False, tooltip="An agent reads the change and points at what to look at")
        pv_agent_show = prism.field(False)
        pv_next = prism.button("Next file", primary=False, tooltip="This one was seen: show the next one")
        pv_send = prism.button("Submit…")
        pv_send_show = prism.field(True)
        pv_note = prism.label("")
        pv_note_show = prism.field(False)
        pv_files_source = review_files
        pv_files = prism.tree_field(review_files)
        pv_file = prism.label("")
        pv_open = prism.button("Open file", primary=False, tooltip="The file itself, at this line")
        pv_open_show = prism.field(False)
        pv_above = prism.button("↑", primary=False, tooltip="Previous change")
        pv_below = prism.button("↓", primary=False, tooltip="Next change")
        pv_diff = prism.document("")
        pv_is_text = prism.field(True)
        pv_is_sides = prism.field(False)  # a file that is not text: what it was, beside what it is
        pv_before = prism.document("")
        pv_now = prism.document("")
        pv_place = prism.label("")
        pv_talk = prism.document("")
        pv_talk_beside = prism.field(True)
        pv_talk_below = prism.field(False)
        pv_may_type = prism.field(False)
        pv_may_write = prism.field(False)
        pv_text = prism.text_area("", rows=4, placeholder="A comment or a question")
        pv_may_delete = prism.field(False)
        pv_save = prism.button("Add to my review", primary=False, tooltip="Sent with the review, not before")
        pv_ask = prism.button("Ask the agent", primary=False)
        pv_may_ask = prism.field(False)
        pv_resolve = prism.button("Resolve", primary=False, tooltip="This conversation needs nothing more")
        pv_may_resolve = prism.field(False)
        pv_delete = prism.button("Delete", primary=False)
        pv_send_popup = prism.popup(modal=True, width=560)
        pv_summary = prism.label("")
        pv_verdict = prism.radio("Comment", list(VERDICTS))
        pv_body = prism.text_area("", rows=5, placeholder="What you think of it as a whole")
        pv_send_now = prism.button("Send")
        pv_send_cancel = prism.button("Cancel", primary=False)
        ag_session = prism.choice([], placeholder="No session")
        ag_plus = prism.button("+", primary=False, tooltip="New agent session")
        ag_header = prism.label(NO_SESSION)
        ag_auto = prism.checkbox(False, "Auto-approve", tooltip="Say yes to everything this session asks")
        ag_more = prism.menu(AGENTS_MORE, ["Review", "Merge", "Pull request…", "Continue", "Discard", "Stop", "Close"], tooltip="What to do with this agent")
        ag_transcript = prism.document("")
        ag_menu = prism.context_menu([])
        ag_left_source = agent_leftovers
        ag_left = prism.tree_field(agent_leftovers)
        ag_has_left = prism.field(False)
        ag_busy = prism.field(False)
        ag_next = prism.label("")  # the message that goes when the turn ends
        ag_next_show = prism.field(False)
        ag_next_back = prism.button(icons.discard, primary=False, tooltip="Take it back to the prompt, to change it or not send it")
        ag_prompt = prism.text_area(
            "",
            rows=1,
            max_rows=10,
            mono=False,
            placeholder="Ask the agent: / commands, @ files, # symbols",
            tooltip="Enter sends, Shift+Enter starts a new line. Paste a picture to show it to the agent.",
        )
        ag_cancel = prism.button("Cancel", primary=False)
        ag_matches = prism.list_field([])
        ag_matches_show = prism.field(False)
        ag_model = prism.menu("Model", [], tooltip="The model that answers")
        ag_model_show = prism.field(False)
        ag_thought_level = prism.menu("Effort", [], tooltip="How long it thinks")
        ag_thought_level_show = prism.field(False)
        ag_mode = prism.menu("Mode", [], tooltip="What it may do without asking")
        ag_mode_show = prism.field(False)
        ag_others = prism.menu(AGENTS_MORE, [], tooltip="Its other options")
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
        ag_discard_popup = prism.popup(modal=True, width=480)
        ag_discard_text = prism.label("", wrap=True)
        ag_discard_yes = prism.button("Discard")
        ag_discard_no = prism.button("Cancel", primary=False)
        ag_popup = prism.popup(modal=True, width=600)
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
        ag_place_show = prism.field(True)
        ag_new_auto_show = prism.field(True)
        ag_unasked = prism.field(False)
        ag_unasked_text = prism.label("Others wrote part of this, and this agent's commands are not asked here.", wrap=True)
        ag_agent = prism.choice([], placeholder="Agent")
        ag_place = prism.choice([THIS_FOLDER, OWN_COPY], default=THIS_FOLDER)
        ag_place_note = prism.label("", wrap=True)
        ag_project = prism.choice([], tooltip="Another project you trust: the agent gets a worktree there")
        ag_projects_show = prism.field(False)
        ag_machine = prism.choice([THIS_COMPUTER], tooltip="Where the agent works: it can be on a clone of this project elsewhere, over ssh")
        ag_machine_show = prism.field(False)
        ag_elsewhere = prism.text_field("", placeholder="box:~/prog/project")
        ag_elsewhere_show = prism.field(False)
        ag_elsewhere_note = prism.label("", wrap=True)
        ag_elsewhere_noted = prism.field(False)
        ag_issue = prism.label("")
        ag_issue_show = prism.field(False)
        ag_task = prism.text_area("", rows=6, max_rows=12, mono=False)
        ag_may_continue = prism.field(True)
        ag_new_auto = prism.checkbox(False, "Auto-approve")
        ag_start = prism.button("Start")
        ag_cancel_new = prism.button("Cancel", primary=False)
        git_rows_source = changes
        git_rows = prism.tree_field(changes)
        git_none = prism.label("")
        trust_popup = prism.popup(modal=True, width=480)
        trust_text = prism.label("", wrap=True)
        trust_yes = prism.button("Trust")
        trust_no = prism.button("Not now", primary=False)
        gt_menu = prism.context_menu([])
        df_menu = prism.context_menu([])
        bl_there = prism.field(False)
        bl_line = prism.button("", primary=False, tooltip="Who wrote the caret's line (git blame): opens the commit in the History tab")
        sa_popup = prism.popup(modal=True, width=420)
        sa_text = prism.label("Set your changes aside for later: the files go back to the last commit", tooltip="git stash")
        sa_name = prism.text_field("", placeholder="A name to know them by")
        sa_new_there = prism.field(False)
        sa_new = prism.checkbox(True, "The new files too", tooltip="git stash --include-untracked")
        sa_yes = prism.button("Set aside", tooltip="git stash push")
        sa_no = prism.button("Cancel", primary=False)
        og_there = prism.field(False)
        og_text = prism.label("", wrap=True)
        og_ready = prism.field(False)
        og_can_skip = prism.field(False)
        og_go = prism.button("Continue", tooltip="Once no conflict is left (git --continue)")
        og_skip = prism.button("Skip", primary=False, tooltip="Go on without this commit (git --skip)")
        og_abort = prism.button("Abort", primary=False, tooltip="Back to where the branch was (git --abort)")
        discard_popup = prism.popup(modal=True, width=480)
        discard_text = prism.label("", wrap=True)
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
        delete_confirm = prism.popup(modal=True, width=480)
        delete_text = prism.label("", wrap=True)
        delete_yes = prism.button("Delete")
        delete_no = prism.button("Cancel", primary=False)
        pc_popup = prism.popup(modal=True, width=560)
        pc_title = prism.label("")
        pc_text = prism.label("", wrap=True)
        pc_yes = prism.button("Apply")
        pc_no = prism.button("Cancel", primary=False)
        qt_popup = prism.popup(modal=True, width=480)
        qt_text = prism.label("", wrap=True)
        qt_can_save = prism.field(False)
        qt_save = prism.button("Save all and quit")
        qt_quit = prism.button("Quit anyway", primary=False)
        qt_can_stop = prism.field(False)
        qt_stop = prism.button("Stop the project", primary=False)
        qt_cancel = prism.button("Cancel", primary=False)
        ct_popup = prism.popup(modal=True, width=480)
        ct_text = prism.label("", wrap=True)
        ct_save = prism.button("Save and close")
        ct_discard = prism.button("Close without saving", primary=False)
        ct_cancel = prism.button("Cancel", primary=False)
        tm_tabs = prism.list_field([])
        tm_current = prism.tabs()
        tm_new = prism.button("+", primary=False, tooltip="Open another shell in the project's folder")
        tm_more = prism.menu(MORE, [RENAME, RESTART], tooltip="More")
        tm_name_popup = prism.popup(modal=True, width=400)
        tm_name_title = prism.label("Name of this terminal")
        tm_name = prism.text_field("", placeholder="Name")
        tm_confirm = prism.popup(modal=True, width=480)
        tm_confirm_text = prism.label("", wrap=True)
        tm_yes = prism.button("Yes")
        tm_no = prism.button("Cancel", primary=False)
        hd_source = herdr_tree
        hd_rows = prism.tree_field(herdr_tree)
        hd_menu = prism.context_menu([])
        hd_plus = prism.button("+", primary=False, tooltip="Start an agent or a shell that goes on when Candide closes")
        hd_more = prism.menu(MORE, HERDR_MORE, tooltip="More")
        hd_message = prism.label("", wrap=True)
        hd_has_message = prism.field(True)
        hd_popup = prism.popup(modal=True, width=480)
        hd_machine = prism.choice([])
        hd_folder = prism.text_field("", placeholder="Folder there; empty for the home folder")
        hd_what = prism.choice([])
        hd_task = prism.text_area("", rows=5, placeholder="What it has to do")
        hd_start = prism.button("Start")
        hd_cancel = prism.button("Cancel", primary=False)
        hd_target_popup = prism.popup(modal=True, width=400)
        hd_target_title = prism.label("A machine to add, as for ssh")
        hd_target = prism.text_field("", placeholder="user@host, or a Host of your ssh config")
        tests_source = test_tree
        tests_rows = prism.tree_field(test_tree)
        tests_menu = prism.context_menu([])
        tests_run = prism.button("Run all", tooltip="Run every test of the project")
        tests_run_failed = prism.button("Run failed", primary=False)
        tests_find = prism.button("Find", primary=False, tooltip="Look for new tests, without running any")
        tests_stop = prism.button("Stop", primary=False)
        tests_coverage = prism.checkbox(
            False, "Coverage", tooltip="Also show in the editors which lines the tests ran"
        )
        tests_failed_only = prism.checkbox(False, "Failed only")
        tests_on_save = prism.checkbox(False, "Run on save", tooltip="Each time you save a file, run again what ran last")
        tests_summary = prism.label("")
        tests_idle = prism.field(True)
        tests_by_pytest = prism.field(True)  # else Meson runs them
        tests_counted = prism.field(True)  # the lines they run can be, when asked: Meson and CMake have a build option
        tests_busy = prism.field(False)
        se_source = hits_tree
        se_rows = prism.tree_field(hits_tree)
        se_menu = prism.context_menu([])
        se_query = prism.text_field("", placeholder="Search in the project's files")
        se_case = prism.button("Aa", checked=False, primary=False, tooltip="Match case")
        se_words = prism.button("ab", checked=False, primary=False, tooltip="Whole words")
        se_regex = prism.button(".*", checked=False, primary=False, tooltip="Regular expression")
        se_where = prism.text_field(
            "", placeholder="In: src, *.py, !tests",
            tooltip="Folders, names or patterns. Files git ignores are searched when a path asks for them: ./build",
        )
        se_summary = prism.label("")
        se_hint = prism.field(hints.SEARCH)
        se_replacing = prism.button("Replace", checked=False, primary=False, tooltip="Show or hide the replacement")
        se_replace_row = prism.field(False)
        se_replace_with = prism.text_field("", placeholder="Replace with ($1: the first group of a regular expression)")
        se_replace = prism.button("Replace all\u2026", primary=False)
        se_undo = prism.button("Undo", primary=False, tooltip="Take the last replacement back, in every file")
        se_can_undo = prism.field(False)
        se_replace_popup = prism.popup(modal=True, width=480)
        se_replace_text = prism.label("", wrap=True)
        se_replace_yes = prism.button("Replace")
        se_replace_no = prism.button("Cancel", primary=False)
        problems_source = problem_tree
        problems = prism.tree_field(problem_tree)
        problem_count = prism.label("")
        caret_place = prism.label("")
        console_lines = prism.document()
        console_input = prism.text_field("", placeholder="A line of Python")
        tree_events = prism.channel(0)
        status_events = prism.channel("")
        calls = prism.channel(0)

    window = Window(core, source, initial)
    window._post(core.settled.set)  # runs once the window does
    return window
