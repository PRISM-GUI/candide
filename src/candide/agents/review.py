"""What an agent changed in its worktree, as small hunks to keep or drop one by one.

The agent's version is its worktree as it is now. Every changed file is read three times, as
bytes: its base (the commit the session started from), the agent's file and the user's file.
A hunk is decided by `three_way` against the user's own edits, then spliced in by Python:
keeping writes the user's file, dropping writes the agent's. The worktree is written by an
agent, so only regular files are read or written there, never through a link."""

import errno
import hashlib
import io
import json
import os
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from candide.agents import remote, three_way
from candide.agents.three_way import Edit, Lines
from candide.agents.worktree import AgentWorktree, working_path
from candide.core.files import read_regular, write_bytes_atomic
from candide.core.notebook import is_notebook
from candide.plugins.git import Git

CONFLICT = "you changed these lines too"
NOT_ALONE = "the notebook could not be read with this change alone: in the list of files, K keeps them all and D drops them all"
AGENT_CHANGED = "the agent changed this file since; refresh"
STALE_SAVE = "the agent changed this file since; copy your edits, then choose Discard edits in the tab's menu"
MAX_BYTES = 5 * 1024 * 1024
_ABSENT = "000000"
_LINKS = {"120000", "160000"}
_WHOLE = {"new", "deleted", "binary"}
_BINARY_PROBE = 8000


@dataclass(frozen=True)
class Hunk:
    """Numbered like git's `@@` line: 1-based, and for a count of 0 the line before."""

    path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    removed: tuple[str, ...]  # for display: decoded with replacement, no line ending
    added: tuple[str, ...]
    old_lines: Lines  # exact bytes, applied
    new_lines: Lines


@dataclass(frozen=True)
class FileChanges:
    """kind: "modified", "new", "deleted", "binary" (no hunks; conflicts {0} when the whole
    file conflicts) or "unsupported" (no hunks; `reason` says why Keep and Drop refuse it)."""

    path: str
    kind: str
    hunks: tuple[Hunk, ...]
    conflicts: frozenset[int]
    reason: str = ""
    digest: str = ""  # of what the agent has: only that is kept or dropped; "" for an unsupported one


@dataclass(frozen=True)
class _Session:
    root: Path
    worktree: Path
    where: Path  # the root's twin inside the worktree
    base: str


@dataclass(frozen=True)
class _Entry:
    path: str
    base_mode: str
    base_blob: str
    agent_mode: str


@dataclass(frozen=True)
class _Sides:
    path: str
    kind: str
    reason: str = ""
    base: bytes | None = None
    agent: bytes | None = None
    user: bytes | None = None
    base_permissions: int = 0o644
    agent_ending: bytes = b""  # what "\n" is written back as; "" when the bytes are exact
    user_ending: bytes = b""

    @cached_property
    def user_edits(self) -> list[Edit]:
        """The user's edits of the base: deciding the hunks and keeping them both need them."""
        return three_way.edits(_lines(self.base), _lines(self.user))


class KeptAll(NamedTuple):
    count: int  # hunks kept
    left: list[tuple[str, str]]  # (path, why): "conflict", "unsupported" or "not written"
    written: list[str]  # the user's files written


class _Unsupported(Exception):
    pass


def changes(root: Path, wt: AgentWorktree) -> list[FileChanges]:
    session = _session(root, wt)
    if session is None:
        return []
    files = [_file_changes(sides) for sides in _all_sides(session)]
    return [file for file in files if file is not None]


def keep(root: Path, wt: AgentWorktree, *hunks: Hunk) -> tuple[bool, str]:
    """All of them, of one file, or none."""
    return _on_hunks(root, wt, hunks, _keep)


def drop(root: Path, wt: AgentWorktree, *hunks: Hunk) -> tuple[bool, str]:
    return remote.change(root, wt, lambda: _on_hunks(root, wt, hunks, _drop))


def keep_file(root: Path, wt: AgentWorktree, file: FileChanges) -> tuple[bool, str]:
    """Every change of a file, but those the user changed too."""
    return _on_file(root, wt, file.path, _if_seen(file, _keep_all_of))


def drop_file(root: Path, wt: AgentWorktree, file: FileChanges) -> tuple[bool, str]:
    return remote.change(root, wt, lambda: _on_file(root, wt, file.path, _if_seen(file, _drop_all_of)))


def keep_all(root: Path, wt: AgentWorktree, seen: Iterable[FileChanges]) -> KeptAll:
    """Those of the files `seen`, as they were seen."""
    digests = {file.path: file.digest for file in seen}
    session = _session(root, wt)
    if session is None:
        return KeptAll(0, [], [])
    results = [(sides.path, *_keep_file(session, sides, digests.get(sides.path))) for sides in _all_sides(session)]
    return KeptAll(
        sum(count for _, count, _, _ in results),
        sorted((path, why) for path, _, why, _ in results if why),
        sorted(path for path, _, _, written in results if written),
    )


def write_agent_file(
    root: Path, wt: AgentWorktree, path: str, data: bytes, loaded: bytes
) -> tuple[bool, str]:
    """A review tab's save: the agent's file, written as given, never through a link. Refused
    when the file is no longer `loaded`, the bytes the tab was loaded from: the agent wrote it
    since, and saving would erase that."""
    if not is_plain_relative(path):
        return False, "an unsafe path"
    worktree = Path(wt.path).resolve()
    relative = working_path(root, wt).resolve().relative_to(worktree) / path
    try:
        if _read(worktree / relative, "the agent's file") != loaded:
            return False, STALE_SAVE
    except _Unsupported as error:
        return False, str(error)
    permissions = _permissions(worktree / relative) or _fresh_permissions(worktree / relative)
    return remote.change(root, wt, lambda: _replace(worktree, relative, data, permissions))


def is_plain_relative(path: str) -> bool:
    """A path git may name inside a folder: not empty, not absolute, no `..`."""
    native, posix = Path(path), PurePosixPath(path)
    parts = {*native.parts, *posix.parts}
    return bool(path) and not native.anchor and not posix.is_absolute() and ".." not in parts


def _session(root: Path, wt: AgentWorktree) -> _Session | None:
    root = Path(root).resolve()
    if not Path(wt.path).is_dir():
        return None
    code, out, _ = Git(root)._run(["git", "merge-base", "HEAD", wt.branch])
    if code != 0 or not out.strip():
        return None
    return _Session(root, Path(wt.path).resolve(), working_path(root, wt), out.strip())


def _all_sides(session: _Session) -> list[_Sides]:
    return [_sides(session, entry) for entry in _entries(session)]


def _sides_of(session: _Session, path: str) -> _Sides | None:
    entry = next((e for e in _entries(session) if e.path == path), None)
    return None if entry is None else _sides(session, entry)


def _entries(session: _Session) -> list[_Entry]:
    git = Git(session.where)
    untracked = {path: _Entry(path, _ABSENT, "", _ABSENT) for path in _untracked(git)}
    return list({**untracked, **_raw(git, session.base)}.values())


def _raw(git: Git, base: str) -> dict[str, _Entry]:
    argv = ["git", "diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--no-ext-diff"]
    code, out, _ = git._run_bytes([*argv, "--relative", base])
    fields = out.split(b"\0") if code == 0 else []
    entries = [_entry(head, name) for head, name in zip(fields[0::2], fields[1::2])]
    return {entry.path: entry for entry in entries}


def _entry(head: bytes, name: bytes) -> _Entry:
    base_mode, agent_mode, base_blob, *_ = head.decode("ascii").lstrip(":").split()
    return _Entry(os.fsdecode(name), base_mode, base_blob, agent_mode)


def _untracked(git: Git) -> list[str]:
    code, out, _ = git._run_bytes(["git", "ls-files", "--others", "--exclude-standard", "-z"])
    return [os.fsdecode(name) for name in out.split(b"\0") if name] if code == 0 else []


def _mode_changed(before: str, after: str) -> bool:
    return _ABSENT not in (before, after) and before != after


def _sides(session: _Session, entry: _Entry) -> _Sides:
    """The user's mode is never a reason: Keep writes the user's file with its own mode, and a
    link in its place is refused when it is read."""
    reason = _type_reason(entry) or _path_reason(session, entry.path)
    if reason:
        return _Sides(entry.path, "unsupported", reason)
    try:
        base, converted = _base_bytes(session, entry)
        agent = _read(session.where / entry.path, "the agent's file")
        user = _read(session.root / entry.path, "your file")
    except _Unsupported as error:
        return _Sides(entry.path, "unsupported", str(error))
    permissions = 0o755 if entry.base_mode == "100755" else 0o644
    if not converted:
        return _Sides(entry.path, _kind(base, agent, user), "", base, agent, user, permissions)
    endings = _ending(agent), _ending(user)
    agent, user = _with_lf(agent), _with_lf(user)
    return _Sides(entry.path, _kind(base, agent, user), "", base, agent, user, permissions, *endings)


def _with_lf(data: bytes | None) -> bytes | None:
    return None if data is None else data.replace(b"\r\n", b"\n")


def _ending(data: bytes | None) -> bytes:
    """A file's own line ending, by its first line; a missing one gets git's."""
    return b"\n" if data and not _lines(data)[0].endswith(b"\r\n") else b"\r\n"


def _on_disk(data: bytes | None, ending: bytes) -> bytes | None:
    return data.replace(b"\n", ending) if data is not None and ending else data


def _type_reason(entry: _Entry) -> str:
    if {entry.base_mode, entry.agent_mode} & _LINKS:
        return "a symlink or submodule: only Merge brings it in"
    if _mode_changed(entry.base_mode, entry.agent_mode):
        return "the agent changed its mode: only Merge brings it in"
    return ""


def _path_reason(session: _Session, path: str) -> str:
    if not is_plain_relative(path):
        return "an unsafe path"
    in_worktree = _in_worktree(session, path)
    safe = _parents_safe(session.worktree, in_worktree) and _parents_safe(session.root, Path(path))
    return "" if safe else "inside a symlinked folder"


def _in_worktree(session: _Session, path: str) -> Path:
    return session.where.relative_to(session.worktree) / path


def _parents_safe(top: Path, relative: Path) -> bool:
    """No folder between `top` and the file is a link, and the file's folder stays in `top`."""
    folders = [top.joinpath(*relative.parts[:n]) for n in range(1, len(relative.parts))]
    inside = (top / relative).parent.resolve().is_relative_to(top.resolve())
    return all(_folder_or_missing(folder) for folder in folders) and inside


def _folder_or_missing(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except FileNotFoundError:
        return True


def _base_bytes(session: _Session, entry: _Entry) -> tuple[bytes | None, bool]:
    """The base as git writes it to disk, but with "\\n" where git writes "\\r\\n": then True,
    and the three sides are compared without their endings. Files of such a repository have
    either one: git writes "\\r\\n", agents and editors often "\\n"."""
    if entry.base_mode == _ABSENT:
        return None, False
    git = Git(session.worktree)
    code, size, _ = git._run_bytes(["git", "cat-file", "-s", entry.base_blob])
    if code != 0 or int(size) > MAX_BYTES:
        raise _Unsupported("its base version is too large or unreadable")
    path = _in_worktree(session, entry.path).as_posix()
    code, stored, _ = git._run_bytes(["git", "cat-file", "blob", entry.base_blob])
    filtered, data, _ = git._run_bytes(["git", "cat-file", "--filters", f"--path={path}", entry.base_blob])
    if code != 0 or filtered != 0 or len(data) > MAX_BYTES:
        raise _Unsupported("its base version is too large or unreadable")
    return (stored, True) if data != stored and _with_lf(data) == stored else (data, False)


def _read(path: Path, who: str) -> bytes | None:
    try:
        return read_regular(path, MAX_BYTES, allow_symlink=False)
    except FileNotFoundError:
        return None
    except OSError as error:
        why = "is a symlink" if error.errno == errno.ELOOP else str(error)
        raise _Unsupported(f"{who} {why}") from error


def _kind(base: bytes | None, agent: bytes | None, user: bytes | None) -> str:
    if any(data is not None and b"\0" in data[:_BINARY_PROBE] for data in (base, agent, user)):
        return "binary"
    if base is None:
        return "new"
    return "deleted" if agent is None else "modified"


def _file_changes(sides: _Sides) -> FileChanges | None:
    if sides.kind == "unsupported":
        return FileChanges(sides.path, sides.kind, (), frozenset(), sides.reason)
    shown = [(hunk, state) for hunk, state in _states(sides) if state != "kept"]
    if not shown:
        return None
    conflicts = frozenset(i for i, (_, state) in enumerate(shown) if state == "conflict")
    if sides.kind == "binary":
        return FileChanges(sides.path, "binary", (), conflicts, CONFLICT if conflicts else "", _digest(sides.agent))
    return FileChanges(sides.path, sides.kind, tuple(h for h, _ in shown), conflicts, digest=_digest(sides.agent))


def _states(sides: _Sides) -> list[tuple[Hunk, str]]:
    """Every agent hunk of the file, with "kept", "pending" or "conflict"."""
    if sides.agent == sides.base:
        return []
    if sides.kind in _WHOLE:
        return [(_whole_hunk(sides), _whole_state(sides))]
    base = _lines(sides.base)
    agent_edits = three_way.edits(base, _lines(sides.agent))
    if sides.user is None:
        return [(_hunk(sides.path, edit), "conflict") for edit in agent_edits]
    agent_to_user = three_way.edits(_lines(sides.agent), _lines(sides.user))
    return [
        (_hunk(sides.path, e), three_way.state(e, sides.user_edits, agent_to_user))
        for e in agent_edits
    ]


def _whole_hunk(sides: _Sides) -> Hunk:
    base, agent = _lines(sides.base), _lines(sides.agent)
    return _hunk(sides.path, Edit(0, len(base), 0, len(agent), base, agent))


def _whole_state(sides: _Sides) -> str:
    """No line diff for these: the user's file is the agent's (or both are gone), the base's,
    or something else, which is a conflict (a new file the user also created included)."""
    if sides.user == sides.agent:
        return "kept"
    return "pending" if sides.user == sides.base else "conflict"


def _hunk(path: str, edit: Edit) -> Hunk:
    return Hunk(
        path,
        *_numbered(edit.i1, edit.i2),
        *_numbered(edit.j1, edit.j2),
        _display(edit.old),
        _display(edit.new),
        edit.old,
        edit.new,
    )


def _edit(hunk: Hunk) -> Edit:
    return Edit(
        *_span(hunk.old_start, hunk.old_count),
        *_span(hunk.new_start, hunk.new_count),
        hunk.old_lines,
        hunk.new_lines,
    )


def _numbered(low: int, high: int) -> tuple[int, int]:
    return (low + 1 if high > low else low), high - low


def _span(start: int, count: int) -> tuple[int, int]:
    low = start - 1 if count else start
    return low, low + count


def _display(lines: Lines) -> tuple[str, ...]:
    return tuple(line.decode("utf-8", "replace").rstrip("\r\n") for line in lines)


def _lines(data: bytes | None) -> Lines:
    """Those the review tab shows: a carriage return alone ends none."""
    return tuple(io.BytesIO(data or b""))


def _digest(data: bytes | None) -> str:
    return "deleted" if data is None else hashlib.sha256(data).hexdigest()


def _if_seen(file: FileChanges, act):
    """`act`, unless the agent wrote the file again since `file` was shown."""
    return lambda session, sides, states: act(session, sides, states) if _digest(sides.agent) == file.digest else (False, AGENT_CHANGED)


def _on_hunks(root: Path, wt: AgentWorktree, hunks: tuple[Hunk, ...], act) -> tuple[bool, str]:
    def decide(session: _Session, sides: _Sides, states: list[tuple[Hunk, str]]) -> tuple[bool, str]:
        there = dict(states)
        return act(session, sides, {hunk: there[hunk] for hunk in hunks}) if there.keys() >= set(hunks) else (False, AGENT_CHANGED)

    return _on_file(root, wt, hunks[0].path, decide)


def _on_file(root: Path, wt: AgentWorktree, path: str, act) -> tuple[bool, str]:
    """Reads the file again, so a decision never rests on what the files were when the list was made."""
    session = _session(root, wt)
    if session is None:
        return False, "the agent's session has no common commit with yours"
    sides = _sides_of(session, path)
    if sides is None:
        return False, AGENT_CHANGED
    return (False, sides.reason) if sides.kind == "unsupported" else act(session, sides, _states(sides))


def _keep(session: _Session, sides: _Sides, states: dict[Hunk, str]) -> tuple[bool, str]:
    if "conflict" in states.values():
        return False, CONFLICT
    pending = [hunk for hunk, state in states.items() if state == "pending"]
    return _write_kept(session, sides, pending) if pending else (True, "")


def _drop(session: _Session, sides: _Sides, states: dict[Hunk, str]) -> tuple[bool, str]:
    return _write_dropped(session, sides, list(states))


def _keep_all_of(session: _Session, sides: _Sides, states: list[tuple[Hunk, str]]) -> tuple[bool, str]:
    if pending := [hunk for hunk, state in states if state == "pending"]:
        return _write_kept(session, sides, pending)
    return (False, CONFLICT) if any(state == "conflict" for _, state in states) else (True, "")


def _drop_all_of(session: _Session, sides: _Sides, states: list[tuple[Hunk, str]]) -> tuple[bool, str]:
    return _write_dropped(session, sides, [hunk for hunk, state in states if state != "kept"])


def _write_dropped(session: _Session, sides: _Sides, hunks: list[Hunk]) -> tuple[bool, str]:
    if sides.kind in _WHOLE:
        data = sides.base
    else:
        data = b"".join(three_way.dropped(_lines(sides.base), _lines(sides.agent), [_edit(hunk) for hunk in hunks]))
    if _breaks(sides.path, sides.agent, data):
        return False, NOT_ALONE
    relative = _in_worktree(session, sides.path)
    permissions = _permissions(session.worktree / relative) or sides.base_permissions
    return _replace(session.worktree, relative, _on_disk(data, sides.agent_ending), permissions)


def _keep_file(session: _Session, sides: _Sides, seen: str | None) -> tuple[int, str, bool]:
    """(hunks kept, why the file is left or "", whether the user's file was written)."""
    if sides.kind == "unsupported":
        return 0, "unsupported", False
    states = _states(sides)
    if any(state != "kept" for _, state in states) and _digest(sides.agent) != seen:
        return 0, "changed since", False
    pending = [hunk for hunk, state in states if state == "pending"]
    conflicted = any(state == "conflict" for _, state in states)
    if pending and not _write_kept(session, sides, pending)[0]:
        return 0, "not written", False
    return len(pending), "conflict" if conflicted else "", bool(pending)


def _write_kept(session: _Session, sides: _Sides, hunks: list[Hunk]) -> tuple[bool, str]:
    if sides.kind in _WHOLE:
        data = sides.agent
    else:
        edits = [_edit(hunk) for hunk in hunks]
        data = b"".join(three_way.kept(_lines(sides.user), edits, sides.user_edits))
    if _breaks(sides.path, sides.user, data):
        return False, NOT_ALONE
    target = session.root / sides.path
    permissions = _permissions(target) or _fresh_permissions(session.where / sides.path)
    return _replace(session.root, Path(sides.path), _on_disk(data, sides.user_ending), permissions)


def _breaks(path: str, before: bytes | None, after: bytes | None) -> bool:
    """Whether a notebook that could be read no longer can: its lines are JSON, and some go together."""
    return is_notebook(path) and before is not None and after is not None and _is_json(before) and not _is_json(after)


def _is_json(data: bytes) -> bool:
    try:
        json.loads(data)
    except (ValueError, RecursionError):
        return False
    return True


def _permissions(path: Path) -> int | None:
    """A regular file's mode bits; None for anything else, a link included."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return None
    return mode & 0o777 if stat.S_ISREG(mode) else None


def _fresh_permissions(agent_file: Path) -> int:
    """A new file's mode, as git would check it out: only the agent's exec bit is taken, never
    its other bits (world-write included), and the umask applies."""
    executable = (_permissions(agent_file) or 0) & 0o111
    return (0o755 if executable else 0o644) & ~_UMASK


def _read_umask() -> int:
    # Python cannot read the umask without setting it: done once, at import, so the brief
    # change cannot race a file created later by another thread.
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


_UMASK = _read_umask()


def _replace(top: Path, relative: Path, data: bytes | None, permissions: int) -> tuple[bool, str]:
    """Writes `data` at top/relative, or removes the file for None, never through a link.
    simplify: folders are checked, then the file is written by path, so an agent racing to
    swap a folder for a link in between could redirect a write; walking with dir_fd (POSIX)
    would close that."""
    if not _parents_safe(top, relative):
        return False, "inside a symlinked folder"
    target = top / relative
    try:
        if data is None:
            _remove_regular(target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(target, data, permissions)
    except OSError as error:
        return False, str(error)
    return True, ""


def _remove_regular(path: Path) -> None:
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise OSError(f"{path.name} is not a regular file")
    path.unlink()
