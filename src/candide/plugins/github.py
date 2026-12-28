"""GitHub pull requests through the gh command line: list, checkout, target and create."""

import pathlib
import shutil
import subprocess

from candide.plugins.git import _SAFE, Git
from candide.plugins.git_guard import guarded
from candide.plugins.git import _environment as _git_environment
from candide.plugins.github_link import link_to_lines
from candide.plugins.github_model import (
    Draft,
    Issue,
    Job,
    LineComment,
    PrTarget,
    PullCommits,
    Release,
    Run,
    PullRequest,
    RemoteRepository,
    Repository,
    Thread,
    own_remote,
    parse_issues,
    parse_jobs,
    parse_line_comments,
    parse_pull_commits,
    parse_release,
    parse_releases,
    parse_runs,
    parse_pull_requests,
    parse_repositories,
    parse_repository,
    parse_thread,
    commit_link,
    pr_link,
    pr_target,
    proposed,
    remote_owner,
    review_request,
)

_NETWORK_SECONDS = 60.0
_SECONDS = 10.0
_MOST_TOLD = 30  # commits of a branch, in the text of its pull request
_PR_FIELDS = "number,title,author,headRefName,isDraft,statusCheckRollup"
_ISSUE_FIELDS = "number,title,author,labels,assignees"
_THREAD_FIELDS = "number,title,author,state,body,url,labels,comments"
_VIEW_FIELDS = {"issue": _THREAD_FIELDS, "pr": f"{_THREAD_FIELDS},reviews,statusCheckRollup"}
_REPOSITORIES = (
    "user/repos?per_page=100&sort=pushed&affiliation=owner,collaborator,organization_member"
)
_REPO_FIELDS = "nameWithOwner,isFork,parent,defaultBranchRef"
_NO_GH = "gh is not installed: see https://cli.github.com"


def _environment() -> dict[str, str]:
    # On top of git's prompt-free environment: gh must never prompt on a terminal nobody
    # can see, and its output must stay plain (no colour, no update nag).
    return {
        **_git_environment(),
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "NO_COLOR": "1",
    }


class GitHub:
    """One repository, driven through the gh command line."""

    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root)

    def problem(self) -> str | None:
        """None when gh is installed and logged in; the reason to fix otherwise."""
        if shutil.which("gh") is None:
            return _NO_GH
        code, _, _ = self._run(["gh", "auth", "status"], _NETWORK_SECONDS)
        return None if code == 0 else "gh is not logged in: run gh auth login"

    def on_github(self) -> bool:
        """Whether any remote is on GitHub: without one there are no pull requests to show."""
        return any(remote_owner(url) is not None for url in self._remotes().values())

    def pull_requests(self) -> list[PullRequest]:
        code, out, err = self._run(
            [
                "gh",
                "pr",
                "list",
                "--state",
                "open",
                "--limit",
                "100",
                "--json",
                _PR_FIELDS,
            ],
            _NETWORK_SECONDS,
        )
        if code != 0:
            raise RuntimeError(err.strip() or f"gh pr list exited with code {code}")
        return parse_pull_requests(out)

    def issues(self) -> list[Issue]:
        return parse_issues(
            self._read("issue", "list", "--state", "open", "--limit", "200", "--json", _ISSUE_FIELDS)
        )

    def thread(self, kind: str, number: int) -> Thread:
        """An issue ("issue") or a pull request ("pr") with its comments."""
        return parse_thread(kind, self._read(kind, "view", str(number), "--json", _VIEW_FIELDS[kind]))

    def comment(self, kind: str, number: int, body: str) -> tuple[bool, str]:
        return self._action(["gh", kind, "comment", str(number), "--body", body], _NETWORK_SECONDS)

    def create_issue(self, title: str, body: str) -> tuple[bool, str]:
        return self._action(
            ["gh", "issue", "create", "--title", title, "--body", body], _NETWORK_SECONDS
        )

    def runs(self) -> list[Run]:
        """The newest runs of the project's workflows, on every branch."""
        fields = "databaseId,workflowName,headBranch,headSha,displayTitle,status,conclusion,url"
        return parse_runs(self._read("run", "list", "--limit", "50", "--json", fields))

    def newest_commit(self) -> str:
        """The last one of the repository's default branch."""
        return self._read("api", "repos/{owner}/{repo}/commits/HEAD", "--jq", ".sha").strip()

    def jobs(self, run: int) -> list[Job]:
        return parse_jobs(self._read("run", "view", str(run), "--json", "jobs"))

    def failure_log(self, job: int) -> str:
        return self._read("run", "view", "--job", str(job), "--log-failed")

    def rerun_failed(self, run: int) -> tuple[bool, str]:
        code, out, err = self._run(["gh", "run", "rerun", str(run), "--failed"], _NETWORK_SECONDS)
        return code == 0, out if code == 0 else err

    def releases(self) -> list[Release]:
        fields = "tagName,name,publishedAt,isDraft"
        return parse_releases(self._read("release", "list", "--limit", "30", "--json", fields))

    def release(self, tag: str) -> Release:
        fields = "tagName,name,publishedAt,isDraft,url,body,assets"
        return parse_release(self._read("release", "view", "--json", fields, "--", tag))

    def pull_commits(self, number: int) -> PullCommits:
        return parse_pull_commits(
            self._read("pr", "view", str(number), "--json", "url,baseRefOid,headRefOid,title")
        )

    def line_comments(self, repository: str, number: int) -> list[LineComment]:
        fields = ".[] | {user, created_at, body, path, side, line, author_association}"
        path = f"repos/{repository}/pulls/{number}/comments?per_page=100"
        return parse_line_comments(self._read("api", "--paginate", path, "--jq", fields))

    def send_review(
        self, repository: str, number: int, head: str, verdict: str, body: str, drafts: list[Draft]
    ) -> tuple[bool, str]:
        """Sends the drafts and the verdict as one review of the commit `head`."""
        path = f"repos/{repository}/pulls/{number}/reviews"
        code, out, err = self._run(
            ["gh", "api", "--method", "POST", path, "--input", "-", "--jq", ".html_url"],
            _NETWORK_SECONDS,
            text_in=review_request(head, verdict, body, drafts),
        )
        return code == 0, out if code == 0 else err

    def login(self) -> str:
        return self._read("api", "user", "--jq", ".login").strip()

    def repositories(self) -> list[RemoteRepository]:
        """Every repository the user can push to or was given, the last pushed first."""
        fields = ".[] | {full_name, description, private}"
        return parse_repositories(self._read("api", "--paginate", _REPOSITORIES, "--jq", fields))

    def _read(self, *arguments: str) -> str:
        """What a gh command prints; RuntimeError with gh's own words when it fails."""
        code, out, err = self._run(["gh", *arguments], _NETWORK_SECONDS)
        if code != 0:
            raise RuntimeError(err.strip() or f"gh {arguments[0]} exited with code {code}")
        return out

    def checkout(self, number: int) -> tuple[bool, str]:
        return self._action(["gh", "pr", "checkout", str(number)], _NETWORK_SECONDS)

    def pr_link(self, number: int) -> str | None:
        """The pull request's GitHub URL; None without a GitHub remote."""
        return pr_link(self._remotes(), number)

    def commit_link(self, sha: str) -> str | None:
        """The commit's GitHub URL; None without a GitHub remote."""
        return commit_link(self._remotes(), sha)

    def lines_link(self, git: Git, path: str, text: str, lines: tuple[int, int] | None) -> str:
        """ValueError says why there is none."""
        return link_to_lines(git, self._remotes(), path, text, lines)

    def target(self, base: str) -> PrTarget:
        """Where a pull request opens; an empty `base` is that repository's default branch."""
        code, out, err = self._run(
            ["gh", "api", "user", "--jq", ".login"], _NETWORK_SECONDS
        )
        if code != 0:
            raise RuntimeError(err.strip() or "could not read the gh login")
        login = out.strip()

        remotes = self._remotes()
        remote = own_remote(remotes, login)
        if remote is None:
            raise RuntimeError("no GitHub remote of yours")
        owner, name = remote_owner(remotes[remote])

        repository = self._repository(f"{owner}/{name}")
        branch = self._branch()
        if not base:
            opens_in = self._repository(repository.parent) if repository.is_fork else repository
            base = opens_in.default_branch
        return pr_target(remote, repository, branch, base)

    def proposed(self, target: PrTarget) -> tuple[str, str]:
        """A title and a text for the branch, from its commits that no server's base branch has."""
        known = self._git_lines("for-each-ref", "--format=%(refname)", f"refs/remotes/*/{target.base}")
        if not known:
            return "", ""
        said = "\n".join(self._git_lines("log", "--reverse", "--no-merges", "--no-show-signature", f"-{_MOST_TOLD}", "--format=%B%x00", "HEAD", "--not", *known))
        return proposed(target.head.partition(":")[2], [message for message in said.split("\0") if message.strip()])

    def _git_lines(self, *args: str) -> list[str]:
        code, out, _err = self._run(["git", *args], _SECONDS, safe_git=True)
        return out.splitlines() if code == 0 else []

    def remotes_of(self, target: PrTarget) -> list[str]:
        """The git remotes a pull request makes its commits public on: the one the branch is pushed
        to, and those of the repository it opens in."""
        opens_in = [
            name
            for name, url in self._remotes().items()
            if "/".join(remote_owner(url) or ()).lower() == target.repo.lower()
        ]
        return list(dict.fromkeys([target.remote, *opens_in]))

    def remote_of(self, repository: str) -> str:
        """The git remote of `repository`, "owner/name"; RuntimeError when no remote is it."""
        for name, url in self._remotes().items():
            if "/".join(remote_owner(url) or ()).lower() == repository.lower():
                return name
        raise RuntimeError(f"no git remote is {repository}")

    def _repository(self, name: str) -> Repository:
        return parse_repository(self._read("repo", "view", name, "--json", _REPO_FIELDS))

    def create(
        self, target: PrTarget, title: str, body: str, draft: bool
    ) -> tuple[bool, str]:
        code, push_out, push_err = self._run(
            ["git", "push", "-u", target.remote, "HEAD"],
            _NETWORK_SECONDS,
            safe_git=True,
        )
        if code != 0:
            return False, push_out + push_err
        argv = [
            "gh",
            "pr",
            "create",
            "--repo",
            target.repo,
            "--head",
            target.head,
            "--base",
            target.base,
            "--title",
            title,
            "--body",
            body,
        ]
        if draft:
            argv.append("--draft")
        code, out, err = self._run(argv, _NETWORK_SECONDS)
        return code == 0, push_out + push_err + out + err

    def _remotes(self) -> dict[str, str]:
        code, out, _ = self._run(
            ["git", "config", "--get-regexp", r"^remote\..*\.url$"],
            _SECONDS,
            safe_git=True,
        )
        remotes = {}
        if code == 0:
            for line in out.splitlines():
                key, _, value = line.partition(" ")
                if key.startswith("remote.") and key.endswith(".url"):
                    remotes[key[len("remote.") : -len(".url")]] = value
        return remotes

    def _branch(self) -> str:
        code, out, err = self._run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], _SECONDS, safe_git=True
        )
        if code != 0:
            raise RuntimeError(err.strip() or "check out a branch first")
        branch = out.strip()
        if branch in ("", "HEAD"):
            raise RuntimeError("check out a branch first")
        return branch

    def _action(self, argv: list[str], timeout: float) -> tuple[bool, str]:
        code, out, err = self._run(argv, timeout)
        return code == 0, out + err

    def _run(
        self, argv: list[str], timeout: float = _SECONDS, safe_git: bool = False, text_in: str = ""
    ) -> tuple[int, str, str]:
        command = [argv[0], *_SAFE, *argv[1:]] if safe_git else argv
        try:
            result = subprocess.run(
                command,
                check=False,
                cwd=self.root,
                env=guarded(_environment(), self.root, self.root),
                capture_output=True,
                input=text_in,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return -1, "", "timed out"
        except FileNotFoundError:
            return 127, "", _NO_GH if argv[0] == "gh" else f"{argv[0]} is not installed"
        return result.returncode, result.stdout, result.stderr
