"""The files that differ between two versions of a repository, with their text and what changed in
them: two commits, or a commit and the files on disk. Few runs of git, however many files."""

from __future__ import annotations

import os
import pathlib
import re
import stat
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from candide.core.files import read_regular
from candide.plugins.git import _NO_PROGRAMS, Git

_SECONDS = 60.0
_MAX_BYTES = 5 * 1024 * 1024
_MOST_NEW_BYTES = 64 * 1024 * 1024
_AT_ONCE = 100  # files named to one run of git
_TRIES = 3
_HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
_SECTION = re.compile(rb"^diff --git ", re.MULTILINE)  # a line of a file begins with +, - or \
_KINDS = {"A": "new", "D": "deleted"}
_FILES = ("100644", "100755", "120000")  # not another repository in this one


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
    version: str = ""  # another one when a file that is not text changes
    # Of a file without its text:
    sizes: tuple[int | None, int | None] = (None, None)  # in bytes, before and after; None: not there
    blobs: tuple[str, str] = ("", "")  # git's names of the two versions; "" for one not there, or on disk
    unread: bool = False  # only because the new files are too much to read together


@dataclass(frozen=True)
class _Entry:
    path: bytes
    status: str  # git's letter
    old: str  # the blobs, "" for none
    new: str

    @property
    def kind(self) -> str:
        return _KINDS.get(self.status, "modified")


def changed_files(git: Git, base: str, head: str | None = None, *, here: bool = False) -> tuple[PullFile, ...]:
    """From the commit `base` to `head`, or to the files on disk. `here`: only those under the
    folder of `git`, named from there; else all of the repository, named from its top."""
    for _ in range(_TRIES):
        files = _read(git, base, head, here)
        if files is not None:
            return files
    raise RuntimeError("the files keep changing: try again in a moment")


def disk_text(root: pathlib.Path, path: str) -> str | None:
    """A link's text is where it points, as git keeps it: never what is there."""
    file = root / path
    try:
        found = os.lstat(file)
        if stat.S_ISLNK(found.st_mode):
            return os.readlink(file).removeprefix("\\\\?\\")  # which Windows puts before a whole path
        if not stat.S_ISREG(found.st_mode) or found.st_size > _MAX_BYTES:
            return None
        return _decoded(file.read_bytes())
    except OSError:
        return None


def disk_version(root: pathlib.Path, path: str) -> str:
    """Of a file whose content is not read: another one once it was written again."""
    try:
        found = os.lstat(root / path)
        return f"{found.st_size} {found.st_mtime_ns}"
    except OSError:
        return ""


def new_files(root: pathlib.Path, paths: Sequence[str]) -> list[PullFile]:
    """Those git does not follow. The smallest are read first: past `_MOST_NEW_BYTES` together, the others are listed only."""
    files, room = [], _MOST_NEW_BYTES
    for size, path in sorted((_size(root / path), path) for path in paths):
        room -= size
        text = disk_text(root, path) if room >= 0 else None
        files.append(whole(path, text) if text is not None else _without_text(root, path, unread=room < 0 < size))
    return files


def _without_text(root: pathlib.Path, path: str, unread: bool) -> PullFile:
    return PullFile(path, "new", None, (), disk_version(root, path), (None, _disk_size(root, path)), unread=unread)


def _disk_size(root: pathlib.Path, path: str) -> int | None:
    """None for what is no file."""
    try:
        found = os.lstat(root / path)
    except OSError:
        return None
    return found.st_size if stat.S_ISREG(found.st_mode) else None


def why_no_text(file: PullFile) -> str:
    """What is known of a file whose text is not there."""
    before, after = file.sizes
    if file.unread:
        why = "read once it is opened"
    else:
        why = "too big to show" if max(before or 0, after or 0) > _MAX_BYTES else "not text"
    sizes = " → ".join(size_text(size) for size in file.sizes if size is not None)
    return ", ".join(filter(None, [why, f"was {sizes}" if after is None and sizes else sizes]))


def size_text(size: int) -> str:
    if size < 1000:
        return f"{size} bytes"
    return f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.1f} kB"


def versions_of(git: Git, file: PullFile) -> tuple[bytes | None, bytes | None]:
    """The bytes of a file without its text, before and after; None for one not there, or too big."""
    before, after = (_blob(git, blob, size) for blob, size in zip(file.blobs, file.sizes))
    if not file.blobs[1] and file.sizes[1] is not None:
        after = _disk_bytes(git.root / file.path)
    return before, after


def _blob(git: Git, name: str, size: int | None) -> bytes | None:
    return _run(git, ["git", "cat-file", "blob", name]) if name and size is not None and size <= _MAX_BYTES else None


def _disk_bytes(file: pathlib.Path) -> bytes | None:
    try:
        return read_regular(file, _MAX_BYTES, allow_symlink=False)
    except OSError:
        return None


def text_of(data: bytes | None) -> str | None:
    return None if data is None else _decoded(data)


def _size(file: pathlib.Path) -> int:
    """What reading it takes."""
    try:
        size = os.lstat(file).st_size
    except OSError:
        return 0
    return size if size <= _MAX_BYTES else 0


def whole(path: str, text: str | None) -> PullFile:
    """A new file."""
    count = text.count("\n") + (not text.endswith("\n")) if text else 0
    return PullFile(path, "new", text, (PullHunk(0, 0, 1, count, ()),) if count else ())


def _read(git: Git, base: str, head: str | None, here: bool) -> tuple[PullFile, ...] | None:
    """None: a file on disk changed meanwhile, so its text and its changes may not agree."""
    span = [base] if head is None else [base, head]
    entries = _entries(git, span, here)
    sizes = _sizes(git, [blob for entry in entries for blob in (entry.old, entry.new if head else "") if blob])
    blobs = _blobs(git, [name for name, size in sizes.items() if size <= _MAX_BYTES])
    texts = {}
    for entry in entries:
        old = blobs.get(entry.old) if entry.kind != "new" else ""
        if entry.kind == "deleted":
            new = ""
        else:
            new = blobs.get(entry.new) if head else _on_disk(git, entry.path)
        texts[entry] = old, new
    readable = [entry for entry, (old, new) in texts.items() if old is not None and new is not None and _utf8(entry.path)]
    hunks = _hunks(git, span, readable, {entry: texts[entry][0] for entry in readable}, here)
    if head is None and any(entry.kind != "deleted" and _on_disk(git, entry.path) != texts[entry][1] for entry in readable):
        return None
    return tuple(
        PullFile(entry.path.decode("utf-8", "replace"), entry.kind, texts[entry][1], hunks[entry])
        if entry in hunks
        else _changed_without_text(git, entry, sizes, bool(head))
        for entry in entries
    )


def _changed_without_text(git: Git, entry: _Entry, sizes: dict[str, int], committed: bool) -> PullFile:
    name = os.fsdecode(entry.path)
    new = entry.new if committed else ""
    after = sizes.get(new) if committed else _disk_size(git.root, name) if entry.kind != "deleted" else None
    version = entry.new if committed else disk_version(git.root, name)
    return PullFile(entry.path.decode("utf-8", "replace"), entry.kind, None, (), version, (sizes.get(entry.old), after), (entry.old, new))


def _entries(git: Git, span: Sequence[str], here: bool) -> list[_Entry]:
    out = _run(git, ["git", "diff", *_NO_PROGRAMS, "--raw", "--no-abbrev", "--no-renames", "-z", *_relative(here), *span, "--"])
    fields = out.split(b"\0")
    entries = []
    for about, path in zip(fields[::2], fields[1::2]):
        old_mode, new_mode, old, new, status = about.decode().removeprefix(":").split(" ")
        entries.append(_Entry(path, status[:1], old if old_mode in _FILES else "", new if new_mode in _FILES else ""))
    return entries


def _sizes(git: Git, names: Sequence[str]) -> dict[str, int]:
    """In bytes, of those that are files."""
    told = _run(git, ["git", "cat-file", "--batch-check"], "".join(f"{name}\n" for name in names).encode())
    rows = (row.split() for row in told.decode().splitlines())
    return {row[0]: int(row[2]) for row in rows if len(row) == 3 and row[1] == "blob"}


def _blobs(git: Git, names: Sequence[str], text_of: Callable[[bytes], str | None] | None = None) -> dict[str, str | None]:
    """The texts of these blobs; None for one that is not text."""
    text_of = text_of or _decoded
    out = _run(git, ["git", "cat-file", "--batch"], "".join(f"{name}\n" for name in names).encode())
    texts, at = {}, 0
    while at < len(out):
        end = out.index(b"\n", at)
        name, _kind, size = out[at:end].decode().split()
        at = end + 1 + int(size)
        texts[name] = text_of(out[end + 1 : at])
        at += 1
    return texts


def _hunks(git: Git, span, entries: Sequence[_Entry], old: dict[_Entry, str], here: bool) -> dict[_Entry, tuple[PullHunk, ...]]:
    sections: dict[_Entry, bytes] = {}
    rest = [entry for entry in entries if entry.status != "T"]
    for some in (rest[at : at + _AT_ONCE] for at in range(0, len(rest), _AT_ONCE)):
        told = [part for part in _SECTION.split(_diff(git, span, some, here)) if part]
        if len(told) == len(some):  # else one is as it was again
            sections.update(zip(some, told))
    for entry in entries:
        if entry not in sections:  # or it has two sections: a file that becomes a link
            sections[entry] = _diff(git, span, [entry], here)
    return {entry: _hunks_of(section, old[entry].split("\n")) for entry, section in sections.items()}


def _diff(git: Git, span, entries: Sequence[_Entry], here: bool) -> bytes:
    # --text: a .gitattributes can ask git not to show a file's changes
    plain = [*_NO_PROGRAMS, "--no-color", "--no-renames", "--text", "-U0", "--inter-hunk-context=0", *_relative(here)]
    where = b":(literal)" if here else b":(top,literal)"
    return _run(git, ["git", "diff", *plain, *span, "--", *(where + entry.path for entry in entries)])


def _hunks_of(section: bytes, old_lines: list[str]) -> tuple[PullHunk, ...]:
    return tuple(_hunk(match, old_lines) for match in _HUNK.finditer(section))


def _hunk(match: re.Match, old_lines: list[str]) -> PullHunk:
    old_start, old_count, new_start, new_count = (1 if g is None else int(g) for g in match.groups())
    removed = old_lines[old_start - 1 : old_start - 1 + old_count] if old_count else []
    return PullHunk(old_start, old_count, new_start, new_count, tuple(removed))


def _relative(here: bool) -> list[str]:
    return ["--relative"] if here else ["--no-relative"]  # a setting asks for it too


def _run(git: Git, argv: list, given: bytes | None = None) -> bytes:
    code, out, err = git._run_bytes(argv, _SECONDS, given)
    if code != 0:
        raise RuntimeError(err.decode("utf-8", "replace").strip() or f"git {argv[1]} failed")
    return out


def _on_disk(git: Git, path: bytes) -> str | None:
    return disk_text(git.root, os.fsdecode(path))


def _utf8(path: bytes) -> bool:
    try:
        return bool(path.decode("utf-8"))
    except UnicodeDecodeError:
        return False


def _decoded(data: bytes) -> str | None:
    if len(data) > _MAX_BYTES or b"\0" in data:
        return None
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None
