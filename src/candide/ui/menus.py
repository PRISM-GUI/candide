"""The menu bar, as data: each item's label, its id (what the user's keys name it by: the command it
runs when there is one), Candide's own key for it and what it needs. The window's _*_chosen methods
act on a label.

A need is a word: "builds" (a build system knows the project) or "no_build", "cube" (a project of STM32CubeIDE or of Keil µVision has no CMake file yet), "targets" (those of a project that compiles its programs), "programs" (it has something to run), "checks" (a linter of its own), "find_errors" (a way to find memory errors or data races: the compiler's checks, valgrind, go's or Miri), "of_c" (one that builds C and C++), "wipes" (what was built can be deleted), "build_folders" (Meson's or CMake's), "build_terminal" (Meson's: it says what its programs need), "profiles" (Cargo's), "modules" (several of Go), "crates" (several crates of Rust, each built alone), "boards" (an Arduino sketch, a PlatformIO or an FPGA project: its board is chosen), "sketch" (the first), "examples" (a library of Arduino has example sketches, and one is built), "zephyr" (a Zephyr project: a board is chosen before anything is built), "perf" (such a project on Linux), "simulates" (an FPGA project), "proofs" (one with assertions), "board" (one for a board, whatever its kind), "flash" (when what it starts with can be written), "board_debug" (when its program can be debugged there), "prism" (its programs have windows made with PRISM, or the Python file that is shown does), "runs" (a file is shown, or there are targets), "presets" (CMake's), "python" (a Python project, or Python files), "cpp" (C or C++ files), "review" (an agent's changes under review), "git" (a repository the user trusts), "commit_checks" (it checks each commit with pre-commit, as its hook would), "github" (a repository with a remote there), "template" (the project was made from one), "kept" (what files were before is kept), "pull" (a pull request or the user's changes under review), "diff" (either, or the diff of a changed file), "file_diff" (that one), "notebook" (one is in front), "script" (one in Python is), "cells" (a notebook, or a script with "# %%" lines), "pieces" (such a script), "requests" (an `.http` or `.rest` file is shown, whose requests are sent from it), "bookmarks" (there is one), "debugged" (a program is or was), "debugging" (a program is paused or running), "memory" (a program in machine code is debugged: its bytes can be read), "instructions" (the debugger shows the program's instructions round where it is), "file_changes" (a language server's change of files can be taken back), "agent.<number>" (the Agents panel has that many tabs) or
"panel.<name>" say what the project has: without it the item is not in the menu, and a menu left
empty is not in the bar. Those of GREYED come and go as one works: without them the item is grey."""

from __future__ import annotations

import re
import sys
from collections.abc import Collection, Iterable, Mapping
from typing import NamedTuple

from candide.core import build_system


class Item(NamedTuple):
    text: str
    id: str = ""  # none for an item another menu has too: its key is set there
    key: str = ""
    needs: str = ""


class Group(NamedTuple):
    """A submenu; one of which the project has a single item is that item."""

    text: str
    items: tuple[Item | str, ...]


SEPARATOR = "-"
SHOW_MEMORY, STOP_ON_CHANGE, DO_NOT_STOP = "Show Memory", "Stop When It Changes", "Do Not Stop When It Changes"  # of a value of the paused program
_ACROSS = "Ctrl+Alt+" if sys.platform == "darwin" else "Alt+"  # Option+Left moves by word in a Mac's text
_GROWS = "Ctrl+Shift+Alt+" if sys.platform == "darwin" else "Shift+Alt+"  # as Option+Shift+Left selects by word there
AGENT_TABS = tuple(f"Agent {at}" for at in range(1, 10))  # by their places, as the tabs of a browser
GREYED = frozenset({"file", "code", "bookmarks", "runs", "tests", "debugging", "debugged"})

FILE_MENU = (
    Item("New File\u2026", "window.new_file", "Ctrl+N"),
    Item("New Project\u2026", "window.new_project"),
    Item("Open Folder\u2026", "window.open_folder", "Ctrl+O"),
    Item("Open Recent\u2026", "window.open_recent"),
    Item("Update from Template", "project.update", needs="template"),
    SEPARATOR,
    Item("&Save", "window.save", "Ctrl+S"),
    Item("Save All", "window.save_all", "Ctrl+Alt+S"),
    Item("Close Tab", "window.close_tab", "Ctrl+W"),
    Item("Close All", "window.close_all"),
    Item("Reopen Closed Tab", "window.reopen_tab", "Ctrl+Shift+T"),
    SEPARATOR,
    Item("Open as Log", "window.open_as_log", needs="file"),
    Item("Compare With\u2026", "window.compare", needs="file"),
    Item("Compare With Clipboard", "window.compare_with_clipboard", needs="file"),
    Item("Deleted Files\u2026", "window.deleted_files", needs="kept"),
    SEPARATOR,
    Item("Settings\u2026", "window.settings", "Ctrl+,"),
    Item("Set Up Tools\u2026", "window.set_up"),
)
# The editor keeps Ctrl+Z, Ctrl+Shift+Z and the find keys while it has the focus; these act from elsewhere.
EDIT_MENU = (
    Item("Undo", "edit.undo", "Ctrl+Z", needs="file"),
    Item("Redo", "edit.redo", "Ctrl+Shift+Z", needs="file"),
    Item("Undo File Changes", "edit.undo_file_changes", needs="file_changes"),
    SEPARATOR,
    Item("Find", "edit.find", "Ctrl+F", needs="file"),
    Item("Replace", "edit.replace", "Ctrl+H", needs="file"),
    Item("Find Next", "edit.find_next", "F3", needs="file"),
    Item("Find Previous", "edit.find_previous", "Shift+F3", needs="file"),
    Item("Find in Files\u2026", "window.find_in_files", "Ctrl+Shift+F"),
    Item("Replace in Files\u2026", "window.replace_in_files", "Ctrl+Shift+H"),
    SEPARATOR,
    Item("Toggle Comment", "edit.toggle_comment", "Ctrl+/", needs="file"),
    Item("Format Document", "edit.format_document", "Shift+Alt+F", needs="file"),
    Item("Format Selection", "edit.format_selection", "Ctrl+K Ctrl+F", needs="file"),
    Item("Quick Fix\u2026", "edit.quick_fix", "Ctrl+.", needs="file"),
    Item("Insert Snippet\u2026", "edit.insert_snippet", needs="file"),
    Item("Document the Function", "edit.document_function", "Ctrl+K Ctrl+D", needs="file"),
    Item("Show What the Call Takes", "edit.show_call", "Ctrl+Shift+Space", needs="file"),
    Group(
        "Refactor",
        (
            Item("Rename Symbol\u2026", "window.rename_symbol", "F2", needs="code"),
            Item("Extract Variable", "edit.extract_variable", "Ctrl+Alt+V", needs="file"),
            Item("Extract Function", "edit.extract_function", "Ctrl+Alt+M", needs="file"),
            Item("Inline Variable", "edit.inline_variable", "Ctrl+Alt+I", needs="file"),
            Item("Organize Imports", "edit.organize_imports", "Shift+Alt+O", needs="file"),
        ),
    ),
    SEPARATOR,
    Group(
        "Lines",
        (
            Item("Move Line Up", "edit.move_line_up", "Alt+Up", needs="file"),
            Item("Move Line Down", "edit.move_line_down", "Alt+Down", needs="file"),
            Item("Duplicate Line", "edit.duplicate_line", "Ctrl+Shift+D", needs="file"),
            Item("Delete Line", "edit.delete_line", "Ctrl+Shift+K", needs="file"),
            Item("Sort Lines", "edit.sort_lines", needs="file"),
            Item("Join Lines", "edit.join_lines", needs="file"),
            Item("Upper Case", "edit.upper_case", needs="file"),
            Item("Lower Case", "edit.lower_case", needs="file"),
        ),
    ),
    Group(
        "Selection",
        (
            Item("Expand Selection", "edit.expand_selection", f"{_GROWS}Right", needs="file"),
            Item("Shrink Selection", "edit.shrink_selection", f"{_GROWS}Left", needs="file"),
            Item("Select to Matching Bracket", "edit.select_to_matching_bracket", needs="file"),
            Item("Select Next Match", "edit.select_next_match", "Ctrl+D", needs="file"),
            Item("Select All Matches", "edit.select_all_matches", "Ctrl+Shift+L", needs="file"),
            Item("Add Caret Above", "edit.add_caret_above", "Ctrl+Alt+Up", needs="file"),
            Item("Add Caret Below", "edit.add_caret_below", "Ctrl+Alt+Down", needs="file"),
        ),
    ),
    Group(
        "Folding",
        (
            Item("Fold", "edit.fold", "Ctrl+-", needs="file"),
            Item("Unfold", "edit.unfold", "Ctrl+=", needs="file"),
            Item("Fold All", "edit.fold_all", "Ctrl+Shift+-", needs="file"),
            Item("Unfold All", "edit.unfold_all", "Ctrl+Shift+=", needs="file"),
        ),
    ),
)
GO_MENU = (
    Item("Go to File\u2026", "window.go_to_file", "Ctrl+P"),
    Item("Go to Symbol in File\u2026", "window.go_to_file_symbol", "Ctrl+Shift+O", needs="file"),
    Item("Go to Symbol in Project\u2026", "window.go_to_project_symbol", "Ctrl+Alt+O"),
    Item("Go to Line\u2026", "window.go_to_line", "Ctrl+G", needs="file"),
    SEPARATOR,
    Item("Go to Definition", "window.go_to_definition", "F12", needs="code"),
    Item("Show Definition Here", "window.show_definition", "Alt+F12", needs="code"),
    Item("Go to Declaration", "window.go_to_declaration", needs="file"),
    Item("Go to Implementation", "window.go_to_implementation", "Ctrl+Alt+F12", needs="code"),
    Item("Go to Type Definition", "window.go_to_type_definition", needs="code"),
    Item("Find References", "window.find_references", "Shift+F12", needs="code"),
    Item("Manual Page", "window.manual_page", needs="cpp"),
    SEPARATOR,
    Item("Switch Header/Source", "window.switch_header_source", "Alt+O", needs="cpp"),
    Item("Switch Code/Test", "window.switch_code_test", "Ctrl+Alt+Shift+T", needs="file"),
    Item("Show Assembly", "window.show_assembly", needs="cpp"),
    Item("Show Structure Layout", "window.show_structure_layout", needs="cpp"),
    Item("Show in the PDF", "window.show_in_pdf", needs="latex"),
    Item("Go to Matching Bracket", "window.go_to_matching_bracket", "Ctrl+Shift+\\", needs="file"),
    SEPARATOR,
    Item("Next Problem", "window.next_problem", "F4"),
    Item("Previous Problem", "window.previous_problem", "Shift+F4"),
    Item("Notes Left in the Code", "window.code_notes"),
    Item("Misspelt Words of the Project", "window.misspelt_words"),
    Group(
        "Bookmark",
        (
            Item("Toggle Bookmark", "window.toggle_bookmark", "Ctrl+Alt+B", needs="file"),
            Item("Next Bookmark", "window.next_bookmark", "Ctrl+Alt+J", needs="bookmarks"),
            Item("Previous Bookmark", "window.previous_bookmark", "Ctrl+Alt+Shift+J", needs="bookmarks"),
            Item("Bookmarks\u2026", "window.bookmarks", "Ctrl+Alt+Shift+B", needs="bookmarks"),
        ),
    ),
    SEPARATOR,
    Item("Last Edit", "window.last_edit", "Ctrl+K Ctrl+Q"),
    Item("Back", "window.back", f"{_ACROSS}Left"),
    Item("Forward", "window.forward", f"{_ACROSS}Right"),
)
BUILD_MENU = (
    Item("Build", "meson.build", "Ctrl+B", needs="builds"),
    Item("Build Target\u2026", "window.build_target", needs="targets"),
    Item("Run Test\u2026", "window.run_test", needs="targets"),
    Item("Check the Code", "window.check_code", needs="checks"),
    Item("Load into the Board", "fpga.load", needs="board"),
    Item("Write to Flash\u2026", "fpga.write_flash", needs="flash"),
    SEPARATOR,
    Item("Reconfigure", "meson.reconfigure", needs="build_folders"),
    Item("Clean", "meson.clean", needs="build_folders"),
    Item("Wipe and Rebuild", "meson.wipe_rebuild", needs="wipes"),
    Item("Cancel", "meson.cancel", needs="builds"),
    SEPARATOR,
    Item("Install\u2026", "window.install_build", needs="build_folders"),
    Item("Make a Package", "meson.package", needs="build_folders"),
    SEPARATOR,
    Item("Board\u2026", "window.choose_board", needs="boards"),
    Item("Build for a Board\u2026", "mcu.build_for", needs="zephyr"),
    Item("Write CMake Files\u2026", "window.write_cube_cmake", needs="cube"),
    Item("Arduino Library\u2026", "window.arduino_library", needs="sketch"),
    Item("Arduino Examples\u2026", "window.arduino_examples", needs="sketch"),
    Item("Sketch\u2026", "window.arduino_sketch", needs="examples"),
    Item("Build Profile\u2026", "window.choose_build_profile", needs="profiles"),
    Item("Go Module\u2026", "window.choose_go_module", needs="modules"),
    Item("Crate\u2026", "window.choose_crate", needs="crates"),
    Item("Preset\u2026", "window.configure_preset", needs="presets"),
    Group(
        "Build Folders",
        (
            Item("Build Folder\u2026", "window.choose_build_folder", needs="build_folders"),
            Item("New Build Folder\u2026", "window.new_build_folder", needs="build_folders"),
            Item("Compare Build Folders\u2026", "window.compare_build_folders", needs="build_folders"),
            Item("Terminal With Its Environment", "window.build_terminal", needs="build_terminal"),
            Item("Delete a Build Folder\u2026", "window.delete_build_folder", needs="build_folders"),
        ),
    ),
)
RUN_MENU = (
    Item("Run File", "window.run_file", "Ctrl+Shift+F10", needs="file"),
    Item("Run Target\u2026", "window.run_target", needs="programs"),
    Item("Run Selected Lines", "run.lines", "Alt+Shift+E", needs="script"),
    Item("Send Request", "window.send_request", needs="requests"),
    Item("Simulate", "window.simulate", "F5", needs="simulates"),
    Item("Run Again", "run.again", "Shift+F10"),
    Item("Run Options\u2026", "window.run_options", needs="runs"),
    Item("My Commands\u2026", "window.my_commands"),
    Item("Show Its Window\u2026", "window.show_window", needs="prism"),
    SEPARATOR,
    Item("Run All Tests", "tests.run", "Ctrl+T", needs="tests"),
    Item("Run Failed Tests", "tests.run_failed", "Ctrl+Alt+F10", needs="tests"),
    Item("Run Test at Cursor", "window.run_test_at_cursor", "Ctrl+Alt+T", needs="tests"),
    Item("Find Memory Errors\u2026", "window.find_memory_errors", needs="find_errors"),
    Item("Prove Assertions", "window.prove", needs="proofs"),
    Item("New Test Bench", "window.new_bench", needs="simulates"),
    SEPARATOR,
    Group(
        "Profile",
        (
            Item("Time It\u2026", "window.time_it", needs="runs"),
            Item("Profile File", "window.profile_file", needs="file"),
            Item("Profile Target\u2026", "window.profile_target", needs="perf"),
            Item("Profile a Running Program\u2026", "window.profile_running"),
            Item("Profile Compile Time", "window.profile_compile_time", needs="cpp"),
            Item("What Fills a Program\u2026", "window.program_sizes", needs="targets"),
            Item("Stack of a Program\u2026", "window.program_stack", needs="of_c"),
        ),
    ),
    SEPARATOR,
    Item("Python Environment\u2026", "window.python_environment", needs="python"),
    Item("Choose Python Environment\u2026", "window.choose_python_environment", needs="python"),
    SEPARATOR,
    Item("Stop", "window.stop", "Ctrl+F2"),
)
# A panel's item has its title: the window finds it by that.
VIEW_MENU = (
    Group(
        "Panels",
        (
            Item("Files", "view.files", needs="panel.files"),
            Item("Outline", "view.outline", needs="panel.outline"),
            Item("Git", "view.git", needs="panel.git"),
            Item("GitHub", "view.github", needs="panel.github"),
            Item("Agents", "view.agents", needs="panel.agents"),
            Item("Herdr", "view.herdr", needs="panel.herdr"),
            Item("Tests", "view.tests", needs="panel.tests"),
            Item("Meson", "view.meson", needs="panel.meson"),
            Item("CMake", "view.cmake", needs="panel.cmake"),
            Item("Cargo", "view.cargo", needs="panel.cargo"),
            Item("Go", "view.go", needs="panel.go"),
            Item("Node", "view.node", needs="panel.node"),
            Item("Python", "view.python", needs="panel.python"),
            Item("Symbol graph", "view.symbol_graph", needs="panel.symbol_graph"),
            SEPARATOR,
            Item("Search", "view.search", needs="panel.search"),
            Item("Problems", "view.problems", needs="panel.problems"),
            Item("Build", "view.build", needs="builds"),
            Item("Output", "view.output", needs="no_build"),
            Item("Run", "view.run", needs="panel.run"),
            Item("Debug", "view.debug", needs="panel.debug"),
            Item("Debug Console", "view.debug_console", needs="panel.debug_console"),
            Item("Console", "view.console", needs="panel.console"),
            Item("Variables", "view.variables", needs="panel.variables"),
            Item("Monitor", "view.monitor", needs="panel.monitor"),
            Item("Board", "view.board", needs="panel.board"),
            Item("Candide Console", "view.scripting"),
        ),
    ),
    Group("Agent Tabs", tuple(Item(text, f"agents.tab_{at}", f"Ctrl+{at}", needs=f"agent.{at}") for at, text in enumerate(AGENT_TABS, 1))),
    Item("Terminal", "window.terminal", "Ctrl+`"),
    Item("New Terminal", "window.new_terminal", "Ctrl+Shift+`"),
    SEPARATOR,
    Item("Start Page", "window.start"),
    Item("Module Map", "window.module_map"),
    Item("Trends", "window.trends"),
    Item("Profile", "window.profile"),
    Item("Waves", "window.waves", needs="simulates"),
    Item("Block Diagram", "window.blocks", needs="simulates"),
    Item("Chip", "window.chip", needs="simulates"),
    SEPARATOR,
    Item("Command Palette\u2026", "window.command_palette", "Ctrl+Shift+P"),
    Item("Show or Hide the Last Panel", "window.toggle_panel", "Ctrl+J"),
    Item("Move Tab to the Other Side", "window.move_tab", "Ctrl+Alt+\\", needs="file"),
    SEPARATOR,
    Group(
        "In the Editor",
        (
            Item("Wrap Long Lines", "window.wrap_lines", "Alt+Z", needs="file"),
            Item("Types and Argument Names", "window.code_hints"),
            Item("Function Headers at the Top", "window.kept_headers"),
            Item("Indentation Lines", "window.indent_guides"),
            Item("Spaces and Tabs", "window.spaces_shown"),
            Item("Text Suggested as You Type", "window.suggestions"),
            Item("Misspelt Words", "window.spelling"),
            Item("Who Wrote Each Line", "window.authors", needs="panel.git"),
        ),
    ),
    Group(
        "Zoom",
        (
            Item("Zoom In", "window.zoom_in", "Ctrl+Alt+="),
            Item("Zoom Out", "window.zoom_out", "Ctrl+Alt+-"),
            Item("Usual Size", "window.zoom_reset", "Ctrl+Alt+0"),
        ),
    ),
    SEPARATOR,
    Item("Reset Layout", "window.reset_layout"),
)
# Jupyter's Shift+Enter would never come here: an editor of PRISM keeps every key without Ctrl or Alt.
CELLS_MENU = tuple(
    item if item == SEPARATOR else item._replace(needs=item.needs or "notebook")
    for item in (
        Item("Run Cell", "notebook.run_cell", "Ctrl+Enter", needs="cells"),
        Item("Run Cell and Go Down", "notebook.run_and_go_down", "Ctrl+Shift+Enter", needs="cells"),
        Item("Run Cells Above", "notebook.run_above", needs="cells"),
        Item("Run All Cells", "notebook.run_all", needs="cells"),
        Item("Debug Cell", "notebook.debug_cell", needs="pieces"),
        Item("Profile Cell", "notebook.profile_cell", needs="cells"),
        SEPARATOR,
        Item("Insert Cell Above", "notebook.insert_above"),
        Item("Insert Cell Below", "notebook.insert_below", "Ctrl+Alt+Enter"),
        Item("Move Cell Up", "notebook.move_up"),
        Item("Move Cell Down", "notebook.move_down"),
        Item("Change to Text", "notebook.to_text"),
        Item("Change to Code", "notebook.to_code"),
        Item("Delete Cell", "notebook.delete_cell"),
        Item("Undo Delete Cell", "notebook.undo_delete"),
        SEPARATOR,
        Item("Interrupt", "notebook.interrupt", needs="cells"),
        Item("Restart Kernel", "notebook.restart", needs="cells"),
        Item("Clear All Results", "notebook.clear", needs="cells"),
        SEPARATOR,
        Item("Save as a Notebook", "notebook.from_script", needs="pieces"),
        Item("Save as a Python Script", "notebook.to_script"),
    )
)
# With JetBrains' keys. Stop is the Run menu's.
DEBUG_MENU = (
    Item("Debug File", "window.debug_file", "Shift+F9", needs="file"),
    Item("Debug Target\u2026", "window.debug_target", needs="programs"),
    Item("Debug a Running Program\u2026", "window.debug_running"),
    Item("Open a Crash\u2026", "window.open_crash", needs="of_c"),
    Item("Debug Test at Cursor", "window.debug_test_at_cursor", needs="tests"),
    Item("Debug on the Board", "mcu.debug", needs="board_debug"),
    SEPARATOR,
    Item("Continue", "debug.continue", "F9", needs="debugging"),
    Item("Step Over", "debug.step_over", "F8", needs="debugging"),
    Item("Step Into", "debug.step_into", "F7", needs="debugging"),
    Item("Step Out", "debug.step_out", "Shift+F8", needs="debugging"),
    Group(
        "By Instruction",
        (
            Item("Step Over One Instruction", "debug.step_over_instruction", needs="instructions"),
            Item("Step Into One Instruction", "debug.step_instruction", needs="instructions"),
            Item("Show the Instructions Here", "window.show_instructions", needs="instructions"),
        ),
    ),
    Item("Run to Cursor", "debug.run_to_cursor", needs="debugging"),
    Item("Pause", "debug.pause", needs="debugging"),
    Item("Restart", "debug.restart", needs="debugged"),
    Item("Stop", needs="debugging"),
    SEPARATOR,
    Item("Show Value as Table", "window.show_value", needs="debugging"),
    Item(SHOW_MEMORY, "window.show_memory", needs="memory"),
    Item(STOP_ON_CHANGE, "window.stop_on_change", needs="memory"),
    SEPARATOR,
    Item("Toggle Breakpoint", "window.toggle_breakpoint", "Ctrl+F8", needs="file"),
    Group(
        "Breakpoint",
        (
            Item("Edit Breakpoint\u2026", "window.edit_breakpoint", needs="file"),
            Item("Hit Count\u2026", "window.edit_hit_count", needs="file"),
            Item("Add Log Point\u2026", "window.add_logpoint", needs="file"),
            Item("Toggle Breakpoint Enabled", "debug.toggle_breakpoint_enabled", needs="file"),
        ),
    ),
)
# The text editor keeps Ctrl+arrows and Ctrl+Z, and F7/F8 are the debugger's; Alt+F5 steps through
# changes as in VS Code.
GIT_MENU = (
    Item("Switch Branch\u2026", "window.switch_branch", needs="panel.git"),
    Item("New Branch\u2026", "window.new_branch", needs="panel.git"),
    Item("Commit of This Line", "window.line_commit", needs="panel.git"),
    Item("Copy GitHub Link", "window.copy_github_link", needs="github"),
    SEPARATOR,
    Item("Review Uncommitted Changes", "review.changes", "Ctrl+Alt+G", needs="git"),
    Item("Review Branch", "review.branch", needs="git"),
    Item("Interface Since a Release\u2026", "window.interface_changes", needs="git"),
    SEPARATOR,
    Item("Check the Changes as a Commit", "window.commit_checks", needs="commit_checks"),
    SEPARATOR,
    Item("Stage or Unstage Lines", "window.stage_lines", "Ctrl+Alt+A", needs="file_diff"),
    Item("Discard Lines", "window.discard_lines", "Ctrl+Alt+Z", needs="file_diff"),
    Item("Next Change", "review.next", "Alt+F5", needs="diff"),
    Item("Previous Change", "review.previous", "Shift+Alt+F5", needs="diff"),
    SEPARATOR,
    Item("Next Conversation", "review.next_talk", "Alt+F8", needs="pull"),
    Item("Previous Conversation", "review.previous_talk", "Shift+Alt+F8", needs="pull"),
    Item("Next File to Review", "review.next_file", "Ctrl+Alt+N", needs="pull"),
    Item("Conversation Below or Beside", "review.move_talk", needs="pull"),
    SEPARATOR,
    Item("Keep Change", "review.keep", "Ctrl+Alt+K", needs="review"),
    Item("Drop Change", "review.drop", "Ctrl+Alt+R", needs="review"),
    Item("Keep All Changes", "review.keep_all", "Ctrl+Alt+Shift+K", needs="review"),
)
# The window's menu fields and what each holds.
BAR = {
    "file_menu": FILE_MENU,
    "edit_menu": EDIT_MENU,
    "view_menu": VIEW_MENU,
    "go_menu": GO_MENU,
    "build_menu": BUILD_MENU,
    "run_menu": RUN_MENU,
    "debug_menu": DEBUG_MENU,
    "cells_menu": CELLS_MENU,
    "git_menu": GIT_MENU,
}


def items() -> list[Item]:
    """Every item a key can be given to."""
    return [item for menu in BAR.values() for item in flat(menu) if item.id]


def flat(menu: Iterable[Item | Group | str]) -> list[Item]:
    """Its items and those of its submenus."""
    return [item for entry in menu if entry != SEPARATOR for item in (flat(entry.items) if isinstance(entry, Group) else [entry])]


def path_of(menu: str, item: Item) -> str:
    """"Run > Profile > Profile File", as the manual says it."""
    group = next((entry.text for entry in BAR[menu] if isinstance(entry, Group) and item in entry.items), "")
    return " > ".join(filter(None, [menu.removesuffix("_menu").capitalize(), group, item.text.replace("&", "")]))


def id_of(menu: str, text: str) -> str:
    """The id of the item that reads `text`; "" for one the window made itself, a kernel's."""
    return next((item.id for item in flat(BAR[menu]) if item.text.replace("&", "") == text), "")


_SAID_AS = {"load": "fpga.load", "simulate": "window.simulate", "test": "tests.run", "test_one": "window.run_test", "build_target": "window.build_target", "check": "window.check_code", "stack": "window.program_stack"}


_ITEM_OF = {
    "run.file": "window.run_file",
    "run.target": "window.run_target",
    "debug.file": "window.debug_file",
    "debug.target": "window.debug_target",
    "debug.running": "window.debug_running",
}
_NOT_IN_MENUS = {
    "mcu.boards": "Listing the boards of Zephyr",
    "debug.test": "Debugging the test",
    "debug.memory": "Reading the memory",
    "debug.instructions": "Showing the instructions",
    "debug.install_adapter": "Installing the debugger",
    "debug.set_value": "Changing a value",
    "language.install_server": "Installing the language server",
    "language.choose_server": "Choosing the language server",
    "language.update_servers": "Updating the language servers",
    "tests.find": "Looking for tests",
    "tests.find_breaking_commit": "Looking for the commit that broke it",
    "fpga.read_design": "Running the design's code to read it",
    "tests.stop": "Stopping the tests",
    "node.install": "Installing the project's packages",
    "node.allow_scripts": "Running the install scripts of its packages",
    "cmake.use_environment": "Setting the build up with the project's Python",
    "meson.setup": "Setting up the build folder",
    "meson.configure": "Changing the build option",
    "meson.configure_all": "Changing the build's options",
    "meson.install": "Building and installing",
    "meson.delete_folder": "Deleting the build folder",
    "meson.select": "Choosing the build folder",
    "arduino.use_board": "Choosing the board",
    "arduino.use_sketch": "Choosing the sketch",
    "micropython.load": "Copying to the board",
    "micropython.install": "Installing mpremote",
    "micropython.install_names": "Getting the names of the board's modules",
    "fpga.use_board": "Choosing the board",
    "platformio.use_board": "Choosing the environment",
    "fpga.new_bench": "Writing a test bench",
    "fpga.prove": "Proving the assertions",
    "meson.find_errors": "Running the tests with the compiler's checks",
    "cmake.find_errors": "Running the tests with the compiler's checks",
    "go.find_races": "Running the tests with go's race detector",
    "cargo.find_errors": "Running the tests in Miri",
    "run.find_errors": "Running under valgrind",
    "run.find_test_errors": "Running the test under valgrind",
    "arduino.install_library": "Installing the library",
    "arduino.install_compiler": "Installing the board's compiler",
    "cargo.select": "Choosing the build profile",
    "cargo.use_crate": "Choosing the crate",
    "go.select": "Choosing the Go module",
    "meson.build_test": "Building the test",
    "meson.setup_preset": "Setting up the preset",
    "meson.build_preset": "Building the preset",
    "meson.test_preset": "Testing the preset",
    "language.choose_formatter": "Choosing the formatter",
    "window.neovim_keys": "Turning Neovim keys on or off",
    "python.create_environment": "Making the Python environment",
    "python.choose_environment": "Choosing the Python environment",
    "python.add_package": "Adding a package",
    "python.remove_package": "Removing a package",
    "python.update_package": "Updating a package",
    "git.update_submodules": "Fetching the project's submodules",
    "git.stash": "Setting changes aside, or taking them back",
    "git.stage_lines": "Staging lines of a file",
    "git.branch": "Renaming or deleting a branch",
    "git.tag": "Sending or deleting a tag",
    "git.delete_on_server": "Deleting a branch or a tag on the server",
    "notebook.edit": "Changing a cell of a notebook",
    "notebook.run": "Running cells of a notebook",
    "notebook.run_script": "Running parts of a script",
    "run.set_options": "Keeping how it runs",
    "run.own": "Running your command",
    "latex.build": "Making the PDF",
    "image.build": "Making the image",
    "image.run": "Running the image",
    "spelling.accept": "Misspelt words",
    "spelling.install": "Installing typos",
    "workflows.install": "Installing actionlint",
    "cube.write_cmake": "Writing the CMake files",
    "keil.write_cmake": "Writing the CMake files",
    "commit_checks.run": "Checking the changes",
    "commit_checks.turn_on": "Turning on the checks of commits",
    "cpp.install_clang_tidy": "Installing clang-tidy",
    "cpp.fix_check": "Fixing what clang-tidy found",
    "run.profile_file": "Profiling a file",
    "run.profile_target": "Profiling a target",
    "run.profile_running": "Profiling a running program",
    "run.profile_compiling": "Timing the compiler",
    "run.sizes": "Reading what fills a program",
    "run.window_picture": "Drawing the window",
    "run.time": "Timing a program",
    "run.open_profile": "Reading the profile",
}


def said(name: str) -> str:
    """The command `name` in the user's words: its menu item, or the name itself."""
    # The ids are Meson's, whatever builds the project: the users' key files name them.
    by_meson = re.sub(rf"^({'|'.join(build_system.names())})\.", "meson.", name)
    menu_id = _SAID_AS.get(name.partition(".")[2] if name.startswith(build_system.of_builds()) else "", _ITEM_OF.get(name, by_meson))
    return next((item.text.replace("&", "").rstrip("\u2026") for item in items() if item.id in (name, menu_id)), _NOT_IN_MENUS.get(name) or _NOT_IN_MENUS.get(by_meson, name))


def default_keys() -> dict[str, str]:
    return {item.id: item.key for item in items() if item.key}


def prism_items(menu: Iterable[Item | Group | str], keys: Mapping[str, str], there: Collection[str], on: Mapping[str, bool] = {}) -> list:
    """The menu as prism.menu() takes it, each item with its key in `keys`. `there`: the needs met; `on`: by id, of what is shown or
    not, whether it is."""
    entries = []
    for entry in menu:
        if isinstance(entry, Group):
            inside = prism_items(entry.items, keys, there, on)
            entries += inside if len(inside) < 2 else [{"text": entry.text, "items": inside}]
        elif entry == SEPARATOR:
            entries.append(entry)
        elif _shown(entry, there):
            enabled = entry.needs not in GREYED or entry.needs in there
            entries.append({"text": entry.text, "shortcut": keys.get(entry.id, ""), "enabled": enabled, **({"checked": on[entry.id]} if entry.id in on else {})})
    return _without_stray_separators(entries)


def usable(item: Item, there: Collection[str]) -> bool:
    """Neither hidden nor grey."""
    return not item.needs or item.needs in there


def is_in_menus(command: str) -> bool:
    return said(command) != command and command not in _NOT_IN_MENUS


def _shown(item: Item, there: Collection[str]) -> bool:
    return not item.needs or item.needs in GREYED or item.needs in there


def _without_stray_separators(items: Iterable[dict | str]) -> list[dict | str]:
    """None first, last or twice in a row."""
    kept: list[dict | str] = []
    for item in items:
        if item != SEPARATOR or (kept and kept[-1] != SEPARATOR):
            kept.append(item)
    return kept[:-1] if kept and kept[-1] == SEPARATOR else kept


def command_items(keys: Mapping[str, str]) -> list[dict]:
    """A menu of the commands the user gave a key to and no other menu shows: a key works
    through its menu item."""
    shown = {item.id for item in items()}
    return [{"text": name, "shortcut": keys[name]} for name in sorted(keys.keys() - shown)]
