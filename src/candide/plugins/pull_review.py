"""A pull request's changes, read from git without checking anything out: fetched as objects, so
neither the user's files nor their branches move, and nothing of it runs."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.changed_files import PullFile, PullHunk, changed_files
from candide.plugins.git import Git
from candide.plugins.github import GitHub
from candide.plugins.github_model import PullCommits, remote_owner

_NETWORK_SECONDS = 120.0
_CONTEXT = 3  # GitHub takes comments on a change and this many lines around it


@dataclass(frozen=True)
class Pull:
    """A change under review: a pull request, or one of the user's own (local_review.py)."""

    repository: str  # "SciQLop/speasy"; the folder of a local one
    number: int  # 0 for a local one
    base: str  # commits: the pull request changes `base` into `head`
    head: str
    files: tuple[PullFile, ...]
    local: str = ""  # "changes" or "branch"
    title: str = ""  # a local one's
    name: str = ""  # a local one's, for what is kept of its review

    @property
    def key(self) -> str:
        """What its drafts and conversations are kept under."""
        return self.name or f"{self.repository}#{self.number}"


def read_pull(github: GitHub, number: int, now: PullCommits, head: str) -> Pull:
    """The pull request as it was at its commit `head`; `now` is what GitHub says of it."""
    git = Git(github.root)
    remote = _remote_of(github, now.repository)
    fetch = ["git", "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", remote]
    older = [head] if head != now.head else []  # a force push may have left it out of the branch
    code, _, err = git._run([*fetch, f"refs/pull/{number}/head", now.base, *older], _NETWORK_SECONDS)
    if code != 0:
        raise RuntimeError(err.strip() or "git fetch failed")
    code, out, _ = git._run(["git", "merge-base", now.base, head])
    if code != 0 or not out.strip():
        raise RuntimeError("the history here does not reach where the pull request started")
    base = out.strip()
    return Pull(now.repository, number, base, head, changed_files(git, base, head))


def commentable(file: PullFile, first: int, last: int) -> bool:
    """Whether GitHub takes a comment on these lines of the new version: all in the text it shows
    for one change, or for changes near enough to be shown together."""
    lines = file.text.count("\n") + (not file.text.endswith("\n")) if file.text else 0
    shown: list[tuple[int, int]] = []
    for start, end in ((a - _CONTEXT, b + _CONTEXT) for a, b in map(_span, file.hunks)):
        if shown and start <= shown[-1][1] + 1:
            start = shown.pop()[0]
        shown.append((start, end))
    return last <= lines and any(start <= first and last <= end for start, end in shown)


def _span(hunk: PullHunk) -> tuple[int, int]:
    if hunk.new_count == 0:  # between two lines
        return hunk.new_start + 1, hunk.new_start
    return hunk.new_start, hunk.new_start + hunk.new_count - 1


def _remote_of(github: GitHub, repository: str) -> str:
    for name, url in github._remotes().items():
        if "/".join(remote_owner(url) or ()).lower() == repository.lower():
            return name
    raise RuntimeError(f"no git remote is {repository}")
