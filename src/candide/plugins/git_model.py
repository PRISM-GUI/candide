"""Pure parsing of git's machine-readable output: status, log and line diffs."""

import dataclasses
import difflib
from dataclasses import dataclass


@dataclass(frozen=True)
class FileChange:
    path: str
    index: str
    worktree: str
    kind: str
    old_path: str = ""


@dataclass(frozen=True)
class GitStatus:
    branch: str
    upstream: str
    ahead: int
    behind: int
    files: list[FileChange]


@dataclass(frozen=True)
class Commit:
    sha: str
    author: str
    time: int
    subject: str


@dataclass(frozen=True)
class LineChange:
    first: int
    count: int
    kind: str


def parse_status(raw: str) -> GitStatus:
    """The NUL-separated stream of `git status --porcelain=v2 --branch -z`."""
    branch = upstream = ""
    ahead = behind = 0
    files: list[FileChange] = []
    records = raw.split("\0")
    i = 0
    while i < len(records) and records[i].startswith("# "):
        key, _, value = records[i][2:].partition(" ")
        if key == "branch.head":
            branch = value
        elif key == "branch.upstream":
            upstream = value
        elif key == "branch.ab":
            plus, _, minus = value.partition(" ")
            ahead, behind = int(plus[1:]), int(minus[1:])
        i += 1
    while i < len(records):
        record = records[i]
        i += 1
        if not record:
            continue  # the trailing NUL
        code, _, _ = record.partition(" ")
        if code == "!":
            continue  # ignored files are not shown
        if code == "?":
            files.append(FileChange(record[2:], "", "", "untracked"))
        elif code == "u":
            fields = record.split(" ")
            files.append(FileChange(" ".join(fields[10:]), *fields[1], "conflicted"))
        elif code in ("1", "2"):
            fields = record.split(" ")
            old = ""
            if code == "2":
                old = records[i]  # the old path is the next NUL field
                i += 1
            offset = 9 if code == "2" else 8
            files.append(
                FileChange(
                    " ".join(fields[offset:]), *fields[1], _kind(code, fields[1]), old
                )
            )
    return GitStatus(branch, upstream, ahead, behind, files)


def within(status: GitStatus, prefix: str) -> GitStatus:
    """The changes under `prefix` (git's `rev-parse --show-prefix`, "sub/"), relative to it: a
    workspace opened inside a repository sees its own paths."""
    if not prefix:
        return status
    files = [
        dataclasses.replace(
            change,
            path=change.path.removeprefix(prefix),
            old_path=change.old_path.removeprefix(prefix),
        )
        for change in status.files
        if change.path.startswith(prefix)
    ]
    return dataclasses.replace(status, files=files)


def _kind(code: str, xy: str) -> str:
    if code == "2":
        return "renamed"
    if "A" in xy:
        return "added"
    if "D" in xy:
        return "deleted"
    return "modified"


def parse_log(raw: str) -> list[Commit]:
    """The records of `git log -z --format=%H%x00%an%x00%at%x00%s`."""
    return [Commit(sha, author, seconds(time), subject) for sha, author, time, subject in log_records(raw, 4)]


def log_records(raw: str, fields: int) -> list[tuple[str, ...]]:
    """The records of a `git log -z` whose format has `fields` fields, `%x00` between them: the one
    byte a commit cannot hold, so nobody's name or message shifts the others."""
    values = raw.split("\0")
    return list(zip(*(iter(values[: len(values) // fields * fields]),) * fields))


def seconds(time: str) -> int:
    return int(time) if time.isdecimal() else 0  # a broken commit has none


def line_changes(old: str, new: str) -> list[LineChange]:
    """The line-level changes from `old` to `new`; `first` is a 0-based line in `new`."""
    changes = []
    matcher = difflib.SequenceMatcher(
        a=old.splitlines(), b=new.splitlines(), autojunk=False
    )
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            changes.append(LineChange(j1, j2 - j1, "added"))
        elif tag == "delete":
            changes.append(LineChange(j1, 0, "deleted"))
        elif tag == "replace":
            changes.append(LineChange(j1, j2 - j1, "modified"))
    return changes


def status_letter(change: FileChange) -> str:
    return {
        "modified": "M",
        "added": "A",
        "deleted": "D",
        "renamed": "R",
        "conflicted": "U",
        "untracked": "?",
    }[change.kind]
