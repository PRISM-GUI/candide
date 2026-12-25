"""The right-click items of the editor tabs, the editor and the output panels."""

from candide.ui.git_view import DIFF
from candide.ui.kept_rows import TAKE_BACK
from candide.ui.menus import NOTEBOOK_MENU, SEPARATOR
from candide.ui.review_window import PREFIX as REVIEW
from candide.ui.tests_panel import ASK

_CLOSE = ["Close saved", "Close all", "Reopen closed tab", "-", "Move to the other side"]  # after the dock's own Close and Close others


def tab_items(name: str, documents: list[str], kept: bool = False) -> list[str]:
    """A file tab offers the file items; a diff or diagram tab only those that close (its name is not a
    path), a review tab also Discard edits, what changed since a `kept` version Take this version back; a panel tab (Problems, Console...) none."""
    if name not in documents:
        return []
    if name.startswith(REVIEW):
        return [*_CLOSE, "Discard edits"]
    if name.startswith((DIFF, "diagram:", "assembly:")):
        return [TAKE_BACK, "-", *_CLOSE] if kept else _CLOSE
    return [
        *_CLOSE,
        "-",
        "Copy path",
        "Copy relative path",
        "Show in Files",
    ]


def output_items(*, copy_selection: bool, clear: bool) -> list[str]:
    """An output panel's items: Copy only where its selection can be read, Clear where it fits."""
    items = ["Copy"] if copy_selection else []
    items.append("Copy all")
    if clear:
        items.append("Clear")
    return items


def editor_items(
    markdown: bool = False, agents: bool = False, cpp: bool = False, waves: bool = False, blocks: bool = False, chip: bool = False, test: bool = False
) -> list[str]:
    """`test`: the line clicked is in one."""
    return [
        *(["Run Test at Cursor", "Debug Test at Cursor", "-"] if test else []),
        "Go to Definition",
        "Find References",
        "Rename Symbol…",
        "Quick Fix…",
        "-",
        "Show in symbol graph",
        "Module map",
        "History of this file",
        "History of these lines",
        *(["Show diagram"] if markdown else []),
        *(["Show Assembly"] if cpp else []),
        *(["Show in Waves"] if waves else []),
        *(["Show in Block Diagram"] if blocks else []),
        *(["Show on the Chip"] if chip else []),
        "-",
        "Format Document",
        "Format Selection",
        *([ASK] if agents else []),
        "-",
        "Cut",
        "Copy",
        "Paste",
    ]


def selected_lines(selection) -> tuple[int, int]:
    """The first and the last line, from 1, of a selection's (line, byte) ends: one that stops before a line's first
    letter does not have that line."""
    (first, _), (last, end) = sorted(selection)
    return first + 1, last + (1 if end > 0 or first == last else 0)


def selected_text(text: str, selection) -> str:
    """The text between two (line, byte) ends; byte offsets are UTF-8, as the editor reports them."""
    (first, start), (last, end) = selection
    lines = [line.encode() for line in text.split("\n")][first : last + 1]
    if len(lines) == 1:
        lines = [lines[0][start:end]]
    else:
        lines[0] = lines[0][start:]
        lines[-1] = lines[-1][:end]
    return b"\n".join(lines).decode()


def notebook_items() -> list[str]:
    """What the menu bar has for a notebook."""
    return [item if item == SEPARATOR else item.text for item in NOTEBOOK_MENU]
