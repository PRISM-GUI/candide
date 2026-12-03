"""What the window shows of git: the status bar's branch, the tree's letters and the Changes
panel's rows. Pure: a GitStatus in, text out."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.git_model import Commit, FileChange, GitStatus, status_letter
from candide.plugins.github_model import PullRequest, pr_label


@dataclass(frozen=True)
class Row:
    label: str
    # ("file", path, staged) opens the file's diff; ("commit", sha) the commit's; ("pr", number)
    # is a pull request (Check out acts on it); None: a heading or a message.
    target: tuple | None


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


def _staged(change: FileChange) -> bool:
    return change.kind not in ("untracked", "conflicted") and change.index != "."


def _unstaged(change: FileChange) -> bool:
    return change.kind in ("untracked", "conflicted") or change.worktree != "."


def _section(title: str, rows: list[Row]) -> list[Row]:
    return [Row(f"{title} ({len(rows)})", None), *rows] if rows else []


def _file_rows(changes, staged: bool) -> list[Row]:
    return [
        Row(f"  {status_letter(c)} {c.path}", ("file", c.path, staged)) for c in changes
    ]


def _pull_rows(pulls: list[PullRequest] | str | None) -> list[Row]:
    """The open pull requests; a str is why gh could not list them; None: not read (no GitHub)."""
    if isinstance(pulls, str):
        return [Row("Pull Requests", None), Row(f"  {pulls}", None)]
    return _section(
        "Pull Requests",
        [Row(f"  {pr_label(pr)}", ("pr", pr.number)) for pr in pulls or []],
    )


def menu_items(row: Row) -> list[str]:
    """The right-click items of a Changes row; a heading offers the section's own action."""
    if row.target is None:
        return ["Stage all"] if row.label.startswith("Changes") else []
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
                Row(f"  {c.sha[:7]} {c.subject} — {c.author}", ("commit", c.sha))
                for c in incoming
            ],
        ),
        *_pull_rows(pulls),
    ]
    return rows or [Row("No changes", None)]
