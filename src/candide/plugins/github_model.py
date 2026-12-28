"""Pure parsing of gh's machine-readable output: pull requests, repositories and remotes."""

import json
import re
from dataclasses import dataclass
from typing import NamedTuple

from candide.core.page_drawings import without_unseen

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
    association: str = ""  # GitHub's word for who they are to the repository: "MEMBER", "NONE"; "" when not told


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
    """The text of an issue or a comment without its hidden parts."""
    return without_unseen(without_hidden(body).replace("\r\n", "\n")).strip()


def without_hidden(body: str) -> str:
    return _HIDDEN.sub("", body)


_QUOTE = re.compile(r"(?:\s|[*+-]\s|\d+[.)]\s)*>\s?")
_FENCE = re.compile(r"\s*(```|~~~)")


def quotes_apart(markdown: str) -> list[tuple[bool, str]]:
    """The text in parts, each with whether it quotes somebody else ("> …"). As Markdown has it, the lines right below a
    quote belong to it, until an empty one."""
    parts: list[tuple[bool, list[str]]] = []
    fenced = quoted = False
    for line in markdown.splitlines():
        mark = None if fenced else _QUOTE.match(line)
        if not quoted and _FENCE.match(line):
            fenced = not fenced
        quoted = mark is not None or (quoted and bool(line.strip()))
        if not parts or parts[-1][0] != quoted:
            parts.append((quoted, []))
        parts[-1][1].append(line[mark.end():] if mark else line)
    return [(quote, "\n".join(lines)) for quote, lines in parts]


@dataclass(frozen=True)
class Run:
    """One run of a workflow."""

    id: int
    workflow: str
    branch: str
    commit: str
    title: str
    state: str  # as for a check: "passing" | "failing" | "pending" | "" (skipped, cancelled)
    url: str


@dataclass(frozen=True)
class Job:
    id: int
    name: str
    state: str
    failed_steps: tuple[str, ...]


def parse_runs(text: str) -> list[Run]:
    """The JSON of `gh run list --json RUN_FIELDS`."""
    return [
        Run(
            item["databaseId"],
            item["workflowName"],
            item["headBranch"],
            item["headSha"],
            item["displayTitle"],
            _run_state(item),
            item["url"],
        )
        for item in json.loads(text)
    ]


def parse_jobs(text: str) -> list[Job]:
    """The JSON of `gh run view --json jobs`."""
    return [
        Job(
            item["databaseId"],
            item["name"],
            _run_state(item),
            tuple(step["name"] for step in item.get("steps") or () if step.get("conclusion") == "failure"),
        )
        for item in json.loads(text)["jobs"]
    ]


class Line(NamedTuple):
    """A row of a list: its text, what is dimmed after it, and how it stands (as a check)."""

    text: str
    note: str
    state: str


def run_line(run: Run) -> Line:
    return Line(run.title, f"{run.workflow}, {run.branch}", run.state)


@dataclass(frozen=True)
class ReleaseFile:
    name: str
    size: int  # bytes
    downloads: int


@dataclass(frozen=True)
class Release:
    tag: str
    name: str
    when: str  # "" for a draft
    draft: bool
    url: str = ""  # this and what follows: only read with the release itself, not with the list
    body: str = ""
    files: tuple[ReleaseFile, ...] = ()


def parse_releases(text: str) -> list[Release]:
    """The JSON of `gh release list`."""
    return [_release(item) for item in json.loads(text)]


def parse_release(text: str) -> Release:
    """The JSON of `gh release view`."""
    return _release(json.loads(text))


def _release(item: dict) -> Release:
    return Release(
        item["tagName"],
        item["name"] or "",
        (item["publishedAt"] or "")[:10],
        item["isDraft"],
        item.get("url", ""),
        item.get("body") or "",
        tuple(ReleaseFile(file["name"], file["size"], file["downloadCount"]) for file in item.get("assets") or ()),
    )


def release_line(release: Release) -> Line:
    name = "" if release.name in ("", release.tag) else release.name
    return Line(release.tag, "  ".join(filter(None, [name, "draft" if release.draft else release.when])), "none")


MARKS = {"passing": "✓", "failing": "✗", "pending": "…"}
_RUN_STATES = {
    "success": "passing", "failure": "failing", "timed_out": "failing", "startup_failure": "failing",
    "action_required": "failing",
}


def _run_state(item: dict) -> str:
    return _RUN_STATES.get(item.get("conclusion") or "", "") if item["status"] == "completed" else "pending"


@dataclass(frozen=True)
class PullCommits:
    repository: str  # where the pull request is: "SciQLop/speasy"
    base: str  # the last commit of the branch it goes into
    head: str  # its own last commit
    title: str = ""


@dataclass(frozen=True)
class LineComment:
    """A comment on a line of a pull request's changes."""

    author: str
    when: str
    body: str
    path: str
    side: str  # "RIGHT": the new version's line | "LEFT": the old one's
    line: int | None  # None: on a version since replaced
    association: str = ""  # as a Comment's


@dataclass(frozen=True)
class Draft:
    """A comment not sent yet, on `line` or from `start` to it."""

    path: str
    side: str
    line: int
    body: str
    start: int | None = None


VERDICTS = {"Comment": "COMMENT", "Approve": "APPROVE", "Request changes": "REQUEST_CHANGES"}


def parse_pull_commits(text: str) -> PullCommits:
    """The JSON of `gh pr view --json url,baseRefOid,headRefOid,title`."""
    data = json.loads(text)
    owner, name = data["url"].split("/")[3:5]
    return PullCommits(f"{owner}/{name}", data["baseRefOid"], data["headRefOid"], data.get("title", ""))


def parse_line_comments(text: str) -> list[LineComment]:
    """GitHub's review comments, one JSON object a line."""
    return [
        LineComment(
            _login(item["user"]),
            item["created_at"][:10],
            item["body"] or "",
            item["path"],
            item.get("side") or "RIGHT",
            item.get("line"),
            item.get("author_association") or "",
        )
        for item in map(json.loads, filter(None, text.splitlines()))
    ]


def review_request(head: str, verdict: str, body: str, drafts: list[Draft]) -> str:
    """The JSON GitHub takes for a review; `verdict` is one of VERDICTS' keys."""

    def comment(draft: Draft) -> dict:
        place = {"path": draft.path, "side": draft.side, "line": draft.line, "body": draft.body}
        return place if draft.start is None else {**place, "start_line": draft.start, "start_side": draft.side}

    return json.dumps(
        {
            "commit_id": head,
            "event": VERDICTS[verdict],
            "body": body,
            "comments": [comment(draft) for draft in drafts],
        }
    )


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
        _comments(data),
        tuple(
            (entry.get("name") or entry.get("context") or "check", _checks([entry]))
            for entry in data.get("statusCheckRollup") or ()
        ),
    )


def _comments(data: dict) -> tuple[Comment, ...]:
    """With what reviews say as a whole, in the order they were written."""
    said = [(each["createdAt"], each) for each in data["comments"]]
    said += [(each["submittedAt"], each) for each in data.get("reviews") or () if each.get("body") and each.get("submittedAt")]
    return tuple(
        Comment(_login(each["author"]), when[:10], each["body"] or "", each.get("authorAssociation") or "")
        for when, each in sorted(said, key=lambda one: one[0])
    )


def parse_repositories(text: str) -> list[RemoteRepository]:
    """One JSON object a line: full_name, description, private."""
    return [
        RemoteRepository(item["full_name"], item["description"] or "", item["private"])
        for item in map(json.loads, filter(None, text.splitlines()))
    ]


def issue_line(issue: Issue) -> Line:
    return Line(f"#{issue.number} {issue.title}", ", ".join([issue.author, *issue.labels]), "none")


def parse_pull_requests(text: str) -> list[PullRequest]:
    """The JSON of `gh pr list --json number,title,author,headRefName,isDraft,statusCheckRollup`."""
    return [
        PullRequest(
            number=item["number"],
            title=item["title"],
            author=_login(item["author"]),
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


def pr_line(pr: PullRequest) -> Line:
    return Line(f"#{pr.number} {pr.title}", f"{pr.author}, draft" if pr.draft else pr.author, pr.checks)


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


def _page(remotes: dict[str, str], what: str) -> str | None:
    """A page of the first GitHub remote; None without one."""
    owner = next(filter(None, map(remote_owner, remotes.values())), None)
    return owner and f"https://github.com/{owner[0]}/{owner[1]}/{what}"


def pr_link(remotes: dict[str, str], number: int) -> str | None:
    return _page(remotes, f"pull/{number}")


def commit_link(remotes: dict[str, str], sha: str) -> str | None:
    return _page(remotes, f"commit/{sha}")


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


def goes_nowhere(target: PrTarget, base: str) -> bool:
    owner, _, branch = target.head.partition(":")
    return branch == base and owner.lower() == target.repo.partition("/")[0].lower()


def proposed(branch: str, messages: list[str]) -> tuple[str, str]:
    """The title and the text of a pull request of these commits, oldest first: a lone one says it all."""
    if len(messages) == 1:
        title, _, body = messages[0].strip().partition("\n")
        return title, body.strip()
    name = re.sub(r"[-_/]+", " ", branch).strip()
    listed = "\n".join(f"- {message.strip().splitlines()[0]}" for message in messages if message.strip())
    return (name[:1].upper() + name[1:], listed) if messages else ("", "")


def pr_target(remote: str, repository: Repository, branch: str, base: str) -> PrTarget:
    owner = repository.name_with_owner.partition("/")[0]
    head = f"{owner}:{branch}"
    repo = repository.parent if repository.is_fork else repository.name_with_owner
    return PrTarget(remote, repo, head, base, f"{head} → {repo}:{base}")
