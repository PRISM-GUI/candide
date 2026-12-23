"""What the window shows of git: the status bar's branch, the tree's letters and the Changes
panel's rows. Pure: a GitStatus in, text out."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.git_model import Commit, FileChange, GitStatus, status_letter
from candide.plugins.github_model import PullRequest, pr_line

# The Changes panel's glyphs (Nerd Font codicons, present in the PRISM font).
ADD = "\U0000EA60"
REMOVE = "\U0000EB3B"
DISCARD = "\U0000EAE2"
FETCH = "\U0000EA77"
PULL = "\U0000EB40"
PUSH = "\U0000EB41"
MORE = "\U0000EA7C"
NEW_PR = "\U0000EBBC"
CHECK_OUT = "\U0000EA64"
REVIEW = "\U0000EA70"


@dataclass(frozen=True)
class Row:
    label: str
    # ("file", path, staged) opens the file's diff; ("commit", sha) the commit's; ("pr", number)
    # is a pull request (Check out acts on it); None: a heading or a message.
    target: tuple | None
    note: str = ""  # dimmed after the label
    letter: str = ""  # git's status letter, in its colour before the label
    checks: str = "none"  # a pull request's: "passing", "failing"...


_TONES = {"A": "added", "?": "added", "M": "modified", "R": "modified", "C": "added", "D": "deleted"}

# How a check or a CI run stands; "none", for one without any, has no icon.
_CHECKS = {
    "passing": ("\uf058", "added"),
    "failing": ("\uf057", "error"),
    "pending": ("\uf110", "info"),
    "": ("\uf056", "muted"),  # skipped or cancelled
}


def check_look(state: str) -> tuple[str | None, str | None]:
    """Its icon and its tone."""
    return _CHECKS.get(state, (None, None))


def letter_tone(letter: str) -> str | None:
    """The colour of a status letter, by name; a conflict's letters are an error's."""
    return _TONES.get(letter, "error") if letter else None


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


def staged_count(status: GitStatus) -> int:
    return sum(1 for change in status.files if _staged(change))


def _staged(change: FileChange) -> bool:
    return change.kind not in ("untracked", "conflicted") and change.index != "."


def _unstaged(change: FileChange) -> bool:
    return change.kind in ("untracked", "conflicted") or change.worktree != "."


def _section(title: str, rows: list[Row]) -> list[Row]:
    return [Row(f"{title} ({len(rows)})", None), *rows] if rows else []


def _file_rows(changes, staged: bool) -> list[Row]:
    return [_file_row(change, staged) for change in changes]


def _file_row(change: FileChange, staged: bool) -> Row:
    folder, _, name = change.path.rstrip("/").rpartition("/")
    return Row(name, ("file", change.path, staged), folder, status_letter(change))


def _pull_rows(pulls: list[PullRequest] | str | None) -> list[Row]:
    """The open pull requests; a str is why gh could not list them; None: not read (no GitHub)."""
    if isinstance(pulls, str):
        return [Row("Pull Requests", None), Row(f"  {pulls}", None)]
    return _section(
        "Pull Requests",
        [Row(line.text, ("pr", pr.number), line.note, checks=pr.checks) for pr in pulls or [] for line in [pr_line(pr)]],
    )


def row_actions(row: Row) -> list[tuple[str, str]]:
    """The row's buttons as (label, glyph) pairs. The label is the row's menu item too, so one
    dispatch serves both."""
    if row.target is None:
        if row.label.startswith("Changes"):
            return [("Review changes", REVIEW), ("Stage all", ADD)]
        if row.label.startswith("Staged"):
            return [("Review changes", REVIEW), ("Unstage all", REMOVE)]
        if row.label.startswith("Pull Requests"):
            return [("New pull request…", NEW_PR)]
        return []
    kind = row.target[0]
    if kind == "file":
        if row.target[2]:
            return [("Unstage", REMOVE)]
        return [("Discard changes", DISCARD), ("Stage", ADD)]
    if kind == "pr":
        return [("Check out", CHECK_OUT)]
    return []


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
    if kind == "pr":
        return ["Check out", "Open in browser", "Copy link"]
    return ["Open diff", "Copy hash"]


def change_rows(
    status: GitStatus,
    incoming: list[Commit],
    pulls: list[PullRequest] | str | None = None,
) -> list[Row]:
    conflicts = [c for c in status.files if c.kind == "conflicted"]
    others = [c for c in status.files if c.kind != "conflicted"]
    rows = [
        *_section("Conflicts", _file_rows(conflicts, False)),
        *_section("Staged", _file_rows(filter(_staged, others), True)),
        *_section("Changes", _file_rows(filter(_unstaged, others), False)),
        *_section(
            "Incoming",
            [
                Row(f"  {c.subject}", ("commit", c.sha), f"{c.author}, {c.sha[:7]}")
                for c in incoming
            ],
        ),
        *_pull_rows(pulls),
    ]
    return rows or [Row("No changes", None)]
