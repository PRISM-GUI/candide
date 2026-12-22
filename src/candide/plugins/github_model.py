"""Pure parsing of gh's machine-readable output: pull requests, repositories and remotes."""

import json
import re
from dataclasses import dataclass

_FAILING = {
    "FAILURE",
    "TIMED_OUT",
    "ACTION_REQUIRED",
    "STARTUP_FAILURE",
    "CANCELLED",
    "ERROR",
}
_PENDING_STATES = {"PENDING", "EXPECTED"}


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    author: str  # author.login
    branch: str  # headRefName
    draft: bool
    checks: str  # "passing" | "failing" | "pending" | "none"


@dataclass(frozen=True)
class Repository:
    name_with_owner: str  # "alice/candide"
    is_fork: bool
    parent: str  # "PRISM-GUI/candide", "" when not a fork
    default_branch: str = "main"


@dataclass(frozen=True)
class PrTarget:
    remote: str  # the git remote the branch is pushed to (the user's own)
    repo: str  # where the PR opens: the parent if a fork, else the repository itself
    head: str  # "alice:my-branch"
    base: str  # "main"
    summary: str  # "alice:my-branch → PRISM-GUI/candide:main"


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    author: str
    labels: tuple[str, ...]
    assignees: tuple[str, ...]


@dataclass(frozen=True)
class Comment:
    author: str
    when: str  # "2026-12-22"
    body: str


@dataclass(frozen=True)
class Thread:
    """An issue or a pull request with its comments."""

    kind: str  # "issue" | "pr"
    number: int
    title: str
    author: str
    state: str  # "OPEN" | "CLOSED" | "MERGED"
    body: str
    url: str
    labels: tuple[str, ...]
    comments: tuple[Comment, ...]
    checks: tuple[tuple[str, str], ...]  # (name, "passing" | "failing" | "pending")


@dataclass(frozen=True)
class RemoteRepository:
    name: str  # "alice/candide"
    description: str
    private: bool


# What issue templates tell the writer only. One never closed hides the rest, as on GitHub.
_HIDDEN = re.compile(r"<!--.*?(-->|\Z)", re.DOTALL)


def visible(body: str) -> str:
    """The text of an issue or a comment without its hidden parts: what the user reads is what an
    agent gets."""
    return _HIDDEN.sub("", body).strip()


def _login(user: dict | None) -> str:
    return (user or {}).get("login") or "ghost"  # GitHub's own name for a deleted account


def _names(labels) -> tuple[str, ...]:
    return tuple(label["name"] for label in labels or ())


def parse_issues(text: str) -> list[Issue]:
    """The JSON of `gh issue list --json number,title,author,labels,assignees`."""
    return [
        Issue(
            item["number"],
            item["title"],
            _login(item["author"]),
            _names(item["labels"]),
            tuple(_login(user) for user in item["assignees"]),
        )
        for item in json.loads(text)
    ]


def parse_thread(kind: str, text: str) -> Thread:
    """The JSON of `gh issue view` or `gh pr view`."""
    data = json.loads(text)
    return Thread(
        kind,
        data["number"],
        data["title"],
        _login(data["author"]),
        data["state"],
        data["body"] or "",
        data["url"],
        _names(data["labels"]),
        tuple(
            Comment(_login(c["author"]), c["createdAt"][:10], c["body"] or "") for c in data["comments"]
        ),
        tuple(
            (entry.get("name") or entry.get("context") or "check", _checks([entry]))
            for entry in data.get("statusCheckRollup") or ()
        ),
    )


def parse_repositories(text: str) -> list[RemoteRepository]:
    """One JSON object a line: full_name, description, private."""
    return [
        RemoteRepository(item["full_name"], item["description"] or "", item["private"])
        for item in map(json.loads, filter(None, text.splitlines()))
    ]


def issue_label(issue: Issue) -> str:
    labels = f"  [{', '.join(issue.labels)}]" if issue.labels else ""
    return f"#{issue.number} {issue.title} — {issue.author}{labels}"


def parse_pull_requests(text: str) -> list[PullRequest]:
    """The JSON of `gh pr list --json number,title,author,headRefName,isDraft,statusCheckRollup`."""
    return [
        PullRequest(
            number=item["number"],
            title=item["title"],
            author=item["author"]["login"],
            branch=item["headRefName"],
            draft=item["isDraft"],
            checks=_checks(item.get("statusCheckRollup")),
        )
        for item in json.loads(text)
    ]


def _checks(rollup) -> str:
    """The CI state from a statusCheckRollup: a list, or null, or missing."""
    if not rollup:
        return "none"
    failing = False
    pending = False
    for entry in rollup:
        if "state" in entry:  # a StatusContext
            state = entry.get("state", "")
            if state in _FAILING:
                failing = True
            elif state in _PENDING_STATES:
                pending = True
        elif entry.get("conclusion", "") in _FAILING:  # a CheckRun
            failing = True
        elif entry.get("status", "") != "COMPLETED":
            pending = True
    if failing:
        return "failing"
    if pending:
        return "pending"
    return "passing"


def pr_label(pr: PullRequest) -> str:
    label = f"#{pr.number} {pr.title} — {pr.author}"
    if pr.draft:
        label += " (draft)"
    mark = {"passing": " ✓", "failing": " ✗", "pending": " …"}.get(pr.checks)
    if mark:
        label += mark
    return label


def parse_repository(text: str) -> Repository:
    """The JSON of `gh repo view <owner/name> --json nameWithOwner,isFork,parent,defaultBranchRef`."""
    data = json.loads(text)
    parent = data.get("parent")
    parent_name = f"{parent['owner']['login']}/{parent['name']}" if parent else ""
    return Repository(
        name_with_owner=data["nameWithOwner"],
        is_fork=data["isFork"],
        parent=parent_name,
        default_branch=(data.get("defaultBranchRef") or {}).get("name") or "main",
    )


def remote_owner(url: str) -> tuple[str, str] | None:
    """(owner, name) of a GitHub remote URL; None for another host or a local path."""
    rest = url.strip()
    for prefix in ("https://", "http://", "ssh://"):
        if rest.startswith(prefix):
            rest = rest[len(prefix) :]
            break
    else:
        if not rest.startswith("git@"):
            return None
    rest = rest.removeprefix("git@")
    if ":" in rest:
        host, _, path = rest.partition(":")
    else:
        host, _, path = rest.partition("/")
    if host != "github.com" or not path:
        return None
    path = path.strip("/")
    path = path.removesuffix(".git")
    owner, sep, name = path.partition("/")
    if not sep or not owner or not name:
        return None
    return owner, name


def pr_link(remotes: dict[str, str], number: int) -> str | None:
    """The pull request's GitHub URL from the first GitHub remote; None without one."""
    for url in remotes.values():
        owner = remote_owner(url)
        if owner is not None:
            return f"https://github.com/{owner[0]}/{owner[1]}/pull/{number}"
    return None


def own_remote(remotes: dict[str, str], login: str) -> str | None:
    """The remote the user owns; else origin if it is a GitHub remote; else None."""
    for name, url in remotes.items():
        owner = remote_owner(url)
        if owner and owner[0].lower() == login.lower():
            return name
    origin = remotes.get("origin")
    if origin is not None and remote_owner(origin) is not None:
        return "origin"
    return None


def pr_target(remote: str, repository: Repository, branch: str, base: str) -> PrTarget:
    owner = repository.name_with_owner.partition("/")[0]
    head = f"{owner}:{branch}"
    repo = repository.parent if repository.is_fork else repository.name_with_owner
    return PrTarget(remote, repo, head, base, f"{head} → {repo}:{base}")
