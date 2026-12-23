"""What changed on GitHub between two looks. Pure functions."""

from __future__ import annotations

from dataclasses import dataclass, field

from candide.plugins.github_model import Issue, PullRequest, Run

_ENDS = {"passing": "passed", "failing": "failed"}


@dataclass(frozen=True)
class Seen:
    issues: list[Issue] = field(default_factory=list)
    pulls: list[PullRequest] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)


@dataclass(frozen=True)
class GitHubNews:
    title: str
    text: str
    marks: bool  # worth a dot on the panel: a CI run that passed is not


def news_between(before: Seen, after: Seen, login: str) -> list[GitHubNews]:
    """New issues and pull requests of others, and CI runs that ended; one entry per kind."""
    opened = [
        *(("issue", entry) for entry in _new(before, after.issues, login)),
        *(("pull request", entry) for entry in _new(before, after.pulls, login)),
    ]
    waited = {run.id for run in before.runs if run.state == "pending"}
    ended = [run for run in after.runs if run.id in waited and run.state in _ENDS]
    ended.sort(key=lambda run: run.state != "failing")
    found = []
    if opened:
        found.append(GitHubNews(_opened_title(opened), _several([f"#{e.number} {e.title}" for _, e in opened]), True))
    if ended:
        failed = any(run.state == "failing" for run in ended)
        lines = [f"{run.workflow} {_ENDS[run.state]} on {run.branch}: {run.title}" for run in ended]
        found.append(GitHubNews("CI failed" if failed else "CI passed", _several(lines), failed))
    return found


def _new(before: Seen, after: list, login: str) -> list:
    """An issue opened again, or that a longer list now holds, is not new: numbers only grow,
    and issues and pull requests share them."""
    last = max((entry.number for entry in (*before.issues, *before.pulls)), default=0)
    return [entry for entry in after if entry.number > last and entry.author != login]


def _opened_title(opened: list) -> str:
    if len(opened) == 1:
        kind, entry = opened[0]
        return f"New {kind} by {entry.author}"
    return f"{len(opened)} new issues and pull requests"


def _several(lines: list[str]) -> str:
    return lines[0] if len(lines) == 1 else f"{lines[0]}, and {len(lines) - 1} more"
