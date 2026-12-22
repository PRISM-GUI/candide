"""A pull request's changes, read from git without checking anything out: fetched as objects, so
neither the user's files nor their branches move, and nothing of it runs."""

from __future__ import annotations

import re
from dataclasses import dataclass

from candide.plugins.git import _NO_PROGRAMS, Git
from candide.plugins.github import GitHub
from candide.plugins.github_model import PullCommits, remote_owner

_NETWORK_SECONDS = 120.0
_MAX_BYTES = 5 * 1024 * 1024
_CONTEXT = 3  # GitHub takes comments on a change and this many lines around it
_HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
_KINDS = {"A": "new", "D": "deleted"}


@dataclass(frozen=True)
class PullHunk:
    """Numbered like git's `@@` line: 1-based, and for a count of 0 the line before."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    removed: tuple[str, ...]


@dataclass(frozen=True)
class PullFile:
    path: str
    kind: str  # "modified" | "new" | "deleted"
    text: str | None  # the new version, "" once deleted; None: not text, or too big
    hunks: tuple[PullHunk, ...]


@dataclass(frozen=True)
class Pull:
    repository: str  # "SciQLop/speasy"
    number: int
    base: str  # commits: the pull request changes `base` into `head`
    head: str
    files: tuple[PullFile, ...]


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
    return Pull(now.repository, number, base, head, tuple(_files(git, base, head)))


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


def _files(git: Git, base: str, head: str):
    code, out, err = git._run_bytes(
        ["git", "diff", *_NO_PROGRAMS, "--name-status", "--no-renames", "-z", base, head]
    )
    if code != 0:
        raise RuntimeError(err.decode("utf-8", "replace").strip() or "git diff failed")
    fields = out.split(b"\0")
    # simplify: three git runs a file, a second or so for a hundred files; `git cat-file --batch`
    # when a huge pull request shows.
    for status, path in zip(fields[::2], fields[1::2]):
        kind = _KINDS.get(status[:1].decode(), "modified")
        try:
            yield _file(git, base, head, path.decode("utf-8"), kind)
        except UnicodeDecodeError:
            yield PullFile(path.decode("utf-8", "replace"), kind, None, ())


def _file(git: Git, base: str, head: str, path: str, kind: str) -> PullFile:
    old = "" if kind == "new" else _text(git, base, path)
    new = "" if kind == "deleted" else _text(git, head, path)
    if old is None or new is None:
        return PullFile(path, kind, None, ())
    # --text: a .gitattributes can ask git not to show a file's changes
    plain = [*_NO_PROGRAMS, "--no-color", "--no-renames", "--text", "-U0", "--inter-hunk-context=0"]
    code, diff, err = git._run_bytes(["git", "diff", *plain, base, head, "--", f":(top,literal){path}"])
    if code != 0:
        raise RuntimeError(f"{path}: {err.decode('utf-8', 'replace').strip() or 'git diff failed'}")
    old_lines = old.split("\n")
    return PullFile(path, kind, new, tuple(_hunk(match, old_lines) for match in _HUNK.finditer(diff)))


def _hunk(match: re.Match, old_lines: list[str]) -> PullHunk:
    old_start, old_count, new_start, new_count = (1 if g is None else int(g) for g in match.groups())
    removed = old_lines[old_start - 1 : old_start - 1 + old_count] if old_count else []
    return PullHunk(old_start, old_count, new_start, new_count, tuple(removed))


def _text(git: Git, commit: str, path: str) -> str | None:
    code, data, _ = git._run_bytes(["git", "show", *_NO_PROGRAMS, "--end-of-options", f"{commit}:{path}"])
    if code != 0 or len(data) > _MAX_BYTES or b"\0" in data:
        return None
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None
