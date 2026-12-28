"""Marks on the lines of files, 0-based as the editor counts them: breakpoints, bookmarks. Each follows
the edits, and the files' names. Observers hear a file's lines after each change; any thread."""

import itertools
import json
import logging
import pathlib
import threading
from collections.abc import Callable
from typing import Protocol

from candide.core.files import read_json, write_atomic

_LOGGER = logging.getLogger(__name__)


class LineMark(Protocol):
    id: int  # the gutter mark's tag: how an edit says which mark is where

    @property
    def kind(self) -> str: ...  # the gutter mark that draws it


class LineMarks[Mark: LineMark]:
    def __init__(self) -> None:
        self._marks: dict[str, dict[int, Mark]] = {}
        self._observers: list[Callable[[str, list[int]], None]] = []
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def _new(self) -> Mark:
        raise NotImplementedError

    def _saved(self, line: int, each: Mark) -> dict:
        raise NotImplementedError

    def _loaded(self, entries: list[dict]) -> dict[int, Mark]:
        raise NotImplementedError

    def lines(self, path: str) -> list[int]:
        with self._lock:
            return sorted(self._marks.get(path, ()))

    def get(self, path: str, line: int) -> Mark | None:
        with self._lock:
            return self._marks.get(path, {}).get(line)

    def items(self, path: str) -> list[tuple[int, Mark]]:
        with self._lock:
            return sorted(self._marks.get(path, {}).items())

    def gutter(self, path: str) -> list[tuple[int, str, int]]:
        """(line, gutter kind, tag) of each mark of the file: what the editor shows."""
        with self._lock:
            return sorted((line, each.kind, each.id) for line, each in self._marks.get(path, {}).items())

    def paths(self) -> list[str]:
        with self._lock:
            return sorted(self._marks)

    def toggle(self, path: str, line: int) -> bool:
        """Adds the mark, or removes it when there; True when it is there now."""
        with self._lock:
            now = set(self._marks.get(path, ())) ^ {line}
            changed = self._replace_lines(path, now)
        if changed:
            self._notify(path)
        return line in now

    def set_lines(self, path: str, lines) -> None:
        """The file's lines are now `lines` (a line's number was clicked): those already there keep
        their mark, the others are new."""
        with self._lock:
            changed = self._replace_lines(path, lines)
        if changed:
            self._notify(path)

    def follow(self, path: str, marks: list[tuple[int, str, int | None]]) -> None:
        """The editor's marks after an edit, (line, gutter kind, tag): each one moves to
        where its tag is now and keeps its fields; one whose tag is gone is dropped."""
        with self._lock:
            old = self._marks.get(path, {})
            by_tag = {each.id: each for each in old.values()}
            new: dict[int, Mark] = {}
            for line, _kind, tag in sorted(marks, key=lambda mark: mark[0]):
                if tag in by_tag:
                    new[line] = by_tag.pop(tag)
            if new == old:
                return
            self._store(path, new)
        self._notify(path)

    def move(self, old: str, new: str) -> None:
        """The file `old` is named `new` now."""
        with self._lock:
            marks = self._marks.pop(old, None)
            if marks is None:
                return
            self._store(new, marks)
        self._notify(old)
        self._notify(new)

    def clamp(self, path: str, line_count: int) -> None:
        """Brings a line past the end of a file of `line_count` lines onto its last one."""
        with self._lock:
            old = self._marks.get(path, {})
            last = max(line_count - 1, 0)
            new: dict[int, Mark] = {}
            for line in sorted(old):
                new.setdefault(max(0, min(line, last)), old[line])
            if new == old:
                return
            self._store(path, new)
        self._notify(path)

    def to_data(self) -> dict[str, list[dict]]:
        """What is worth saving: the lines and what the user said of them."""
        with self._lock:
            return {path: [self._saved(line, each) for line, each in sorted(marks.items())] for path, marks in sorted(self._marks.items())}

    def restore(self, data: dict[str, list[dict]]) -> None:
        """Replaces everything with saved data; the observers hear each file."""
        with self._lock:
            before = set(self._marks)
            self._marks = {path: self._loaded(entries) for path, entries in data.items() if entries}
            touched = before | set(self._marks)
        for path in sorted(touched):
            self._notify(path)

    def observe(self, callback: Callable[[str, list[int]], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _replace_lines(self, path: str, lines) -> bool:
        """The file's marks become those of `lines`; True when that changed them. The lock is held."""
        old = self._marks.get(path, {})
        new = {line: old[line] if line in old else self._new() for line in set(lines)}
        if new == old:
            return False
        self._store(path, new)
        return True

    def _store(self, path: str, marks: dict[int, Mark]) -> None:
        if marks:
            self._marks[path] = marks
        else:
            self._marks.pop(path, None)

    def _notify(self, path: str) -> None:
        lines = self.lines(path)
        for callback in list(self._observers):
            try:
                callback(path, lines)
            except Exception:
                _LOGGER.exception("an observer of the marks failed")


_MAX_FILE_BYTES = 1_000_000
_MAX_PER_PATH = 1000
_MAX_TOTAL = 10000


def _within_limits(saved: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """The first marks, as many as the limits allow; one warning when some are dropped."""
    room = _MAX_TOTAL
    limited: dict[str, list[dict]] = {}
    for path, entries in saved.items():
        kept = entries[: min(_MAX_PER_PATH, room)]
        room -= len(kept)
        if kept:
            limited[path] = kept
    if sum(map(len, limited.values())) < sum(map(len, saved.values())):
        _LOGGER.warning("too many saved marks of lines (limits: %d a file, %d in all): the rest are dropped", _MAX_PER_PATH, _MAX_TOTAL)
    return limited


_MAX_KEY = 1000


def _is_project_file(root: pathlib.Path, key) -> bool:
    """Whether a saved key names a file of the project; a key that is odd (not text, absolute,
    leaving the project, too long, holding a NUL) is not one, and costs nothing else."""
    if not isinstance(key, str) or len(key) > _MAX_KEY or "\x00" in key:
        return False
    relative = pathlib.PurePath(key)
    if relative.is_absolute() or ".." in relative.parts:
        return False
    try:
        return (root / relative).exists()
    except (OSError, ValueError):
        return False


def read_saved(file: pathlib.Path, root: pathlib.Path, valid: Callable[[object], bool]) -> dict[str, list[dict]]:
    """The saved marks, less the files that are gone and what is over the limits; nothing
    when the file is missing, broken, nested too deep or over 1 MB."""
    data = read_json(file, _MAX_FILE_BYTES, allow_symlink=False)
    if not isinstance(data, dict):
        return {}
    saved = {
        path: [entry for entry in entries if valid(entry)]
        for path, entries in itertools.islice(data.items(), _MAX_TOTAL)
        if isinstance(entries, list) and _is_project_file(root, path)
    }
    return _within_limits({path: entries for path, entries in saved.items() if entries})


def write_saved(file: pathlib.Path, data: dict[str, list[dict]]) -> None:
    if file.is_symlink():
        raise OSError(f"{file} is a symlink: not writing through it")
    write_atomic(file, json.dumps(data, indent=1) + "\n")


def keep(marks: LineMarks, file: pathlib.Path, root: pathlib.Path, valid: Callable[[object], bool]) -> None:
    """Loads the project's marks, then saves them after each change that changes what is saved."""
    marks.restore(read_saved(file, root, valid))
    saved = marks.to_data()
    writing = threading.Lock()  # the snapshot is taken inside it: the last save written is the newest

    def save(_path: str, _lines: list[int]) -> None:
        nonlocal saved
        with writing:
            data = marks.to_data()
            if data == saved:
                return
            try:
                write_saved(file, data)
                saved = data
            except OSError:
                _LOGGER.exception("could not save %s", file.name)

    marks.observe(save)
