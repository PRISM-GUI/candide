"""What the window shows of git: the status bar's branch, the tree's letters and the Changes
panel's rows. Pure: a GitStatus in, text out."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass

from prism import icons

from candide.core.ago import ago
from candide.core.notebook import is_notebook
from candide.plugins.git_model import Commit, FileChange, GitStatus, status_letter
from candide.plugins.git_ongoing import why
from candide.plugins.git_stash import Aside

DIFF = "diff:"  # what a diff tab's name begins with
DIFF_LANGUAGE = "patch"  # not "diff": KDE's definition of that name, once downloaded, draws the removed lines in green

# The Changes tab's glyphs (Nerd Font codicons, present in the PRISM font).
ADD = icons.add
REMOVE = icons.remove
DISCARD = icons.discard
FETCH = icons.sync
PULL = icons.repo_pull
PUSH = icons.repo_push
MORE = icons.ellipsis
REVIEW = icons.eye
SOLVED = icons.check
TAKE_BACK = icons.discard
TAKE_ASIDE, LOOK, DROP_ASIDE = "Take back", "Look", "Drop…"
MARK_SOLVED, ASK_CONFLICT = "Mark as solved", "Ask an agent about it…"
MERGE_CELLS = "Merge cell by cell"


@dataclass(frozen=True)
class Row:
    label: str
    # ("file", path, staged) opens the file's diff; ("commit", sha) the commit's; ("conflict", path, whose the first side
    # is, whose the second) the file; ("aside", sha, name) the diff of what was set aside; None: a heading or a message.
    target: tuple | None
    note: str = ""  # dimmed after the label
    letter: str = ""  # git's status letter, in its colour before the label


_TONES = {"A": "added", "?": "added", "M": "modified", "R": "modified", "C": "added", "D": "deleted"}

# How a check or a CI run stands; "none", for one without any, has no icon.
_CHECKS = {
    "passing": (icons.pass_, "added"),
    "failing": (icons.error, "error"),
    "pending": (icons.loading, "info"),
    "": (icons.circle_slash, "muted"),  # skipped or cancelled
}


def check_look(state: str) -> tuple[str | None, str | None]:
    """Its icon and its tone."""
    return _CHECKS.get(state, (None, None))


def letter_tone(letter: str) -> str | None:
    """The colour of a status letter, by name; a conflict's letters are an error's."""
    return _TONES.get(letter, "error") if letter else None


def after_discarding(lost: list[str]) -> str:
    """`lost`: the files the local history does not keep."""
    if not lost:
        return "What it was stays in its history."
    others = "" if len(lost) == 1 else f" and {len(lost) - 1} more"
    return f"This cannot be undone: {lost[0]}{others} is not kept in the local history."


def after_dropping(lost: list[str]) -> str:
    return after_discarding(lost) if lost else "Its files stay in their histories."


def branch_summary(status: GitStatus) -> str:
    parts = [status.branch]
    if status.ahead:
        parts.append(f"↑{status.ahead}")
    if status.behind:
        parts.append(f"↓{status.behind}")
    text = " ".join(parts)
    conflicted = sum(change.kind == "conflicted" for change in status.files)
    return f"{text} · {conflicted} conflicted" if conflicted else text


def tree_letters(status: GitStatus) -> dict[str, str]:
    return {change.path: status_letter(change) for change in status.files}


def staged_files(status: GitStatus) -> list[str]:
    return [change.path for change in status.files if _staged(change)]


def files_to_stage(status: GitStatus) -> list[str]:
    """What committing without staging first takes: all the changes, none while a conflict is left."""
    if any(change.kind == "conflicted" for change in status.files):
        return []
    return [change.path for change in status.files if _unstaged(change)]


def _staged(change: FileChange) -> bool:
    return change.kind not in ("untracked", "conflicted") and change.index != "."


def _unstaged(change: FileChange) -> bool:
    return change.kind in ("untracked", "conflicted") or change.worktree != "."


def _section(title: str, rows: list[Row]) -> list[Row]:
    return [Row(f"{title} ({len(rows)})", None), *rows] if rows else []


def _file_rows(changes, staged: bool) -> list[Row]:
    return [_file_row(change, staged) for change in changes]


def _conflict_row(change: FileChange, sides: tuple[str, str]) -> Row:
    row = _file_row(change, False)
    note = ", ".join(filter(None, (row.note, why(change, sides))))
    return dataclasses.replace(row, target=("conflict", change.path, *sides), note=note)


def _file_row(change: FileChange, staged: bool) -> Row:
    folder, _, name = change.path.rstrip("/").rpartition("/")
    return Row(name, ("file", change.path, staged), folder, status_letter(change))


def row_actions(row: Row) -> list[tuple[str, str]]:
    """The row's buttons as (label, glyph) pairs. The label is the row's menu item too, so one
    dispatch serves both."""
    if row.target is None:
        if row.label.startswith("Changes"):
            return [("Review changes", REVIEW), ("Stage all", ADD)]
        if row.label.startswith("Staged"):
            return [("Review changes", REVIEW), ("Unstage all", REMOVE)]
        return []
    kind = row.target[0]
    if kind == "file":
        if row.target[2]:
            return [("Unstage", REMOVE)]
        return [("Discard changes", DISCARD), ("Stage", ADD)]
    return {"conflict": [(MARK_SOLVED, SOLVED)], "aside": [(TAKE_ASIDE, TAKE_BACK)]}.get(kind, [])


def menu_items(row: Row) -> list[str]:
    """The right-click items of a Changes row; a heading offers the section's own action."""
    if row.target is None:
        return [label for label, _glyph in row_actions(row)]
    kind = row.target[0]
    if kind == "file":
        stage = "Unstage" if row.target[2] else "Stage"
        return [
            "Open diff",
            "Open file",
            stage,
            "Discard changes",
            "-",
            "Copy path",
            "Show in Files",
        ]
    if kind == "conflict":
        _kind, path, first, second = row.target
        takes = [*([MERGE_CELLS] if is_notebook(path) else []), f"Take {first}", f"Take {second}"]
        return ["Open file", *takes, ASK_CONFLICT, MARK_SOLVED, "-", "Copy path", "Show in Files"]
    if kind == "aside":
        return [LOOK, TAKE_ASIDE, "-", DROP_ASIDE]
    return ["Open diff", "Copy hash"]


def change_rows(
    status: GitStatus,
    incoming: list[Commit],
    sides: tuple[str, str] = ("yours", "theirs"),
    asides: Sequence[Aside] = (),
    now: float = 0,
) -> list[Row]:
    conflicts = [c for c in status.files if c.kind == "conflicted"]
    others = [c for c in status.files if c.kind != "conflicted"]
    return [
        *_section("Conflicts", [_conflict_row(change, sides) for change in conflicts]),
        *_section("Staged", _file_rows(filter(_staged, others), True)),
        *_section("Changes", _file_rows(filter(_unstaged, others), False)),
        *_section("Set aside", [Row(f"  {aside.name}", ("aside", aside.sha, aside.name), ago(aside.time, now)) for aside in asides]),
        *_section(
            "Incoming",
            [
                Row(f"  {c.subject}", ("commit", c.sha), f"{c.author}, {c.sha[:7]}")
                for c in incoming
            ],
        ),
    ]
