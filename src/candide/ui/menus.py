"""The menu bar, as data: each item's label, its id (what the user's keys name it by: the command it
runs when there is one) and Candide's own key for it. The window's _*_chosen methods act on a label."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NamedTuple


class Item(NamedTuple):
    text: str
    id: str = ""  # none for an item another menu has too: its key is set there
    key: str = ""


SEPARATOR = "-"

FILE_MENU = (
    Item("New Project\u2026", "window.new_project"),
    Item("&Save", "window.save", "Ctrl+S"),
    Item("Go to File\u2026", "window.go_to_file", "Ctrl+P"),
    Item("Command Palette\u2026", "window.command_palette", "Ctrl+Shift+P"),
    Item("Find in Files\u2026", "window.find_in_files", "Ctrl+Shift+F"),
    Item("Settings\u2026", "window.settings", "Ctrl+,"),
)
# The editor keeps Ctrl+Z, Ctrl+Shift+Z and the find keys while it has the focus; these act from elsewhere.
EDIT_MENU = (
    Item("Undo", "edit.undo", "Ctrl+Z"),
    Item("Redo", "edit.redo", "Ctrl+Shift+Z"),
    Item("Find", "edit.find", "Ctrl+F"),
    Item("Replace", "edit.replace", "Ctrl+H"),
    Item("Find Next", "edit.find_next", "F3"),
    Item("Find Previous", "edit.find_previous", "Shift+F3"),
    Item("Format Document", "edit.format_document", "Shift+Alt+F"),
    Item("Quick Fix\u2026", "edit.quick_fix", "Ctrl+."),
)
GO_MENU = (
    Item("Go to Definition", "window.go_to_definition", "F12"),
    Item("Go to Declaration", "window.go_to_declaration"),
    Item("Find References", "window.find_references", "Shift+F12"),
    Item("Switch Header/Source", "window.switch_header_source", "Alt+O"),
    Item("Rename Symbol\u2026", "window.rename_symbol", "F2"),
    Item("Go to Symbol in File\u2026", "window.go_to_file_symbol", "Ctrl+Shift+O"),
    Item("Go to Symbol in Project\u2026", "window.go_to_project_symbol", "Ctrl+Alt+O"),
    Item("Back", "window.back", "Alt+Left"),
    Item("Forward", "window.forward", "Alt+Right"),
)
BUILD_MENU = (
    Item("Build", "meson.build", "Ctrl+B"),
    Item("Build Target\u2026", "window.build_target"),
    Item("Test", "meson.test", "Ctrl+T"),
    Item("Run Test\u2026", "window.run_test"),
    Item("Reconfigure", "meson.reconfigure"),
    Item("Wipe and Rebuild", "meson.wipe_rebuild"),
    Item("Cancel", "meson.cancel"),
    SEPARATOR,
    Item("Trends", "window.trends"),
    SEPARATOR,
    Item("New Build Folder\u2026", "window.new_build_folder"),
    Item("Build Folder\u2026", "window.choose_build_folder"),
)
RUN_MENU = (
    Item("Run File", "window.run_file", "Ctrl+Shift+F10"),
    Item("Run Target\u2026", "window.run_target"),
    Item("Run Again", "run.again", "Shift+F10"),
    SEPARATOR,
    Item("Run All Tests", "tests.run"),
    Item("Run Failed Tests", "tests.run_failed", "Ctrl+Alt+F10"),
    Item("Run Test at Cursor", "window.run_test_at_cursor", "Ctrl+Alt+T"),
    SEPARATOR,
    Item("Stop", "window.stop", "Ctrl+F2"),
    SEPARATOR,
    Item("Terminal", "window.terminal", "Ctrl+`"),
    Item("New Terminal", "window.new_terminal", "Ctrl+Shift+`"),
)
# With JetBrains' keys. Stop is the Run menu's.
DEBUG_MENU = (
    Item("Debug File", "window.debug_file", "Shift+F9"),
    Item("Debug Target\u2026", "window.debug_target"),
    Item("Debug Test at Cursor", "window.debug_test_at_cursor"),
    Item("Continue", "debug.continue", "F9"),
    Item("Step Over", "debug.step_over", "F8"),
    Item("Step Into", "debug.step_into", "F7"),
    Item("Step Out", "debug.step_out", "Shift+F8"),
    Item("Run to Cursor", "debug.run_to_cursor"),
    Item("Pause", "debug.pause"),
    Item("Restart", "debug.restart"),
    Item("Stop"),
    Item("Toggle Breakpoint", "window.toggle_breakpoint", "Ctrl+F8"),
    Item("Edit Breakpoint\u2026", "window.edit_breakpoint"),
    Item("Hit Count\u2026", "window.edit_hit_count"),
    Item("Add Log Point\u2026", "window.add_logpoint"),
    Item("Toggle Breakpoint Enabled", "debug.toggle_breakpoint_enabled"),
)
# The text editor keeps Ctrl+arrows and Ctrl+Z, and F7/F8 are the debugger's; Alt+F5 steps through
# changes as in VS Code.
REVIEW_MENU = (
    Item("Keep Change", "review.keep", "Ctrl+Alt+K"),
    Item("Drop Change", "review.drop", "Ctrl+Alt+R"),
    Item("Next Change", "review.next", "Alt+F5"),
    Item("Previous Change", "review.previous", "Shift+Alt+F5"),
    Item("Keep All Changes", "review.keep_all", "Ctrl+Alt+Shift+K"),
)
# The window's menu fields and what each holds.
BAR = {
    "file_menu": FILE_MENU,
    "edit_menu": EDIT_MENU,
    "go_menu": GO_MENU,
    "build_menu": BUILD_MENU,
    "run_menu": RUN_MENU,
    "debug_menu": DEBUG_MENU,
    "review_menu": REVIEW_MENU,
}


def items() -> list[Item]:
    """Every item a key can be given to."""
    return [item for menu in BAR.values() for item in menu if item != SEPARATOR and item.id]


def default_keys() -> dict[str, str]:
    return {item.id: item.key for item in items() if item.key}


def prism_items(menu: Iterable[Item | str], keys: Mapping[str, str]) -> list:
    """The menu as prism.menu() takes it, each item with its key in `keys`."""
    return [
        item if item == SEPARATOR else {"text": item.text, "shortcut": keys.get(item.id, "")}
        for item in menu
    ]


def command_items(keys: Mapping[str, str]) -> list[dict]:
    """A menu of the commands the user gave a key to and no other menu shows: a key works
    through its menu item."""
    shown = {item.id for item in items()}
    return [{"text": name, "shortcut": keys[name]} for name in sorted(keys.keys() - shown)]
