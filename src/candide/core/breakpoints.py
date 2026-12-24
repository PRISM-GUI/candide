"""Breakpoints per file: 0-based lines, as the editor counts them. Each holds what the user set
(a condition, a hit count, a log message, whether it is on) and what the adapter said of it
(verified, and why not). Observers hear a file's lines after each change; any thread."""

import dataclasses
import itertools
import json
import logging
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.files import read_json, write_atomic

_LOGGER = logging.getLogger(__name__)

_FIELDS = {"condition": "", "hit_condition": "", "log_message": "", "enabled": True}
_SAVED_NAMES = {"condition": "condition", "hit_condition": "hitCondition", "log_message": "logMessage", "enabled": "enabled"}


@dataclass(frozen=True)
class Breakpoint:
    id: int = 0  # the gutter mark's tag: how an edit says which breakpoint is where; not saved
    condition: str = ""
    hit_condition: str = ""
    log_message: str = ""
    enabled: bool = True
    verified: bool = True  # the adapter's word; not saved
    message: str = ""  # why it is not verified; not saved

    @property
    def kind(self) -> str:
        """The gutter mark that draws it."""
        if not self.enabled or not self.verified:
            return "breakpoint-disabled"
        if self.log_message:
            return "logpoint"
        return "breakpoint-conditional" if self.condition or self.hit_condition else "breakpoint"

    def describe(self) -> str:
        """What the gutter hover says, as Markdown; empty for a plain breakpoint."""
        parts = [
            ("Disabled", not self.enabled),
            (f"Not verified: {self.message}".rstrip(": "), not self.verified),
            (f"Condition: `{self.condition}`", bool(self.condition)),
            (f"Hit count: `{self.hit_condition}`", bool(self.hit_condition)),
            (f"Log: `{self.log_message}`", bool(self.log_message)),
        ]
        return "\n\n".join(text for text, held in parts if held)


class Breakpoints:
    def __init__(self) -> None:
        self._marks: dict[str, dict[int, Breakpoint]] = {}
        self._observers: list[Callable[[str, list[int]], None]] = []
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def lines(self, path: str) -> list[int]:
        with self._lock:
            return sorted(self._marks.get(path, ()))

    def get(self, path: str, line: int) -> Breakpoint | None:
        with self._lock:
            return self._marks.get(path, {}).get(line)

    def items(self, path: str) -> list[tuple[int, Breakpoint]]:
        with self._lock:
            return sorted(self._marks.get(path, {}).items())

    def marks(self, path: str) -> list[tuple[int, str]]:
        """(line, gutter kind) of each breakpoint of the file."""
        with self._lock:
            return sorted((line, each.kind) for line, each in self._marks.get(path, {}).items())

    def gutter(self, path: str) -> list[tuple[int, str, int]]:
        """(line, gutter kind, tag) of each breakpoint of the file: what the editor shows."""
        with self._lock:
            return sorted((line, each.kind, each.id) for line, each in self._marks.get(path, {}).items())

    def paths(self) -> list[str]:
        with self._lock:
            return sorted(self._marks)

    def toggle(self, path: str, line: int) -> bool:
        """Adds the breakpoint, or removes it when there; True when it is there now."""
        with self._lock:
            now = set(self._marks.get(path, ())) ^ {line}
        self.set_lines(path, now)
        return line in now

    def set_lines(self, path: str, lines) -> None:
        """The file's lines are now `lines` (a dot was clicked): those already there keep their
        breakpoint, the others are new."""
        with self._lock:
            old = self._marks.get(path, {})
            new = {line: old[line] if line in old else self._new() for line in set(lines)}
            if new == old:
                return
            self._store(path, new)
        self._notify(path)

    def follow(self, path: str, marks: list[tuple[int, str, int | None]]) -> None:
        """The editor's dots after an edit, (line, gutter kind, tag): each breakpoint moves to
        where its tag is now and keeps its fields; one whose tag is gone is dropped."""
        with self._lock:
            old = self._marks.get(path, {})
            by_tag = {each.id: each for each in old.values()}
            new: dict[int, Breakpoint] = {}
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

    def edit(self, path: str, line: int, **fields) -> Breakpoint:
        """Sets the given fields (condition, hit_condition, log_message, enabled) of the
        breakpoint on a line, making it when there is none."""
        unknown = fields.keys() - _FIELDS.keys()
        if unknown:
            raise TypeError(f"no breakpoint field {sorted(unknown)[0]!r}")
        with self._lock:
            old = self._marks.get(path, {})
            changed = dataclasses.replace(old.get(line) or self._new(), **fields)
            if old.get(line) == changed:
                return changed
            self._store(path, {**old, line: changed})
        self._notify(path)
        return changed

    def apply_results(self, path: str, results: list[tuple[int, bool, int | None, str]]) -> None:
        """What the adapter said of the breakpoints it was given: (line asked, verified, line it
        put it on, message). A breakpoint no longer there is not touched."""
        with self._lock:
            old = self._marks.get(path, {})
            new = dict(old)
            for line, verified, moved_to, message in results:
                if line in old:
                    held = new.pop(line)
                    new.setdefault(line if moved_to is None else moved_to, dataclasses.replace(held, verified=verified, message=message))
            if new == old:
                return
            self._store(path, new)
        self._notify(path)

    def reset_verification(self) -> None:
        """No session says anything of them any more."""
        for path in self.paths():
            with self._lock:
                old = self._marks.get(path, {})
                new = {line: dataclasses.replace(each, verified=True, message="") for line, each in old.items()}
                changed = new != old
                if changed:
                    self._store(path, new)
            if changed:
                self._notify(path)

    def clamp(self, path: str, line_count: int) -> None:
        """Brings a line past the end of a file of `line_count` lines onto its last one."""
        with self._lock:
            old = self._marks.get(path, {})
            last = max(line_count - 1, 0)
            new: dict[int, Breakpoint] = {}
            for line in sorted(old):
                new.setdefault(max(0, min(line, last)), old[line])
            if new == old:
                return
            self._store(path, new)
        self._notify(path)

    def to_data(self) -> dict[str, list[dict]]:
        """What is worth saving: the lines and what the user set on them."""
        with self._lock:
            return {path: [_saved(line, each) for line, each in sorted(marks.items())] for path, marks in sorted(self._marks.items())}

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

    def _new(self) -> Breakpoint:
        return Breakpoint(id=next(self._ids))

    def _loaded(self, entries: list[dict]) -> dict[int, Breakpoint]:
        return {line: dataclasses.replace(each, id=next(self._ids)) for line, each in _loaded(entries).items()}

    def _store(self, path: str, marks: dict[int, Breakpoint]) -> None:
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
                _LOGGER.exception("breakpoint observer failed")


def _saved(line: int, each: Breakpoint) -> dict:
    return {"line": line, **{_SAVED_NAMES[name]: getattr(each, name) for name, default in _FIELDS.items() if getattr(each, name) != default}}


_TYPES = {"line": int, "condition": str, "hitCondition": str, "logMessage": str, "enabled": bool}


def _valid(entry) -> bool:
    return (
        isinstance(entry, dict)
        and "line" in entry
        and all(key in _TYPES and type(value) is _TYPES[key] for key, value in entry.items())
    )


def _loaded(entries: list[dict]) -> dict[int, Breakpoint]:
    names = {saved: name for name, saved in _SAVED_NAMES.items()}
    return {
        entry["line"]: Breakpoint(**{names[key]: value for key, value in entry.items() if key in names})
        for entry in entries
    }


_MAX_FILE_BYTES = 1_000_000
_MAX_PER_PATH = 1000
_MAX_TOTAL = 10000


def _within_limits(saved: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """The first breakpoints, as many as the limits allow; one warning when some are dropped."""
    room = _MAX_TOTAL
    limited: dict[str, list[dict]] = {}
    for path, entries in saved.items():
        kept = entries[: min(_MAX_PER_PATH, room)]
        room -= len(kept)
        if kept:
            limited[path] = kept
    if sum(map(len, limited.values())) < sum(map(len, saved.values())):
        _LOGGER.warning("too many saved breakpoints (limits: %d a file, %d in all): the rest are dropped", _MAX_PER_PATH, _MAX_TOTAL)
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


def read_saved(file: pathlib.Path, root: pathlib.Path) -> dict[str, list[dict]]:
    """The saved breakpoints, less the files that are gone and what is over the limits; nothing
    when the file is missing, broken, nested too deep or over 1 MB."""
    data = read_json(file, _MAX_FILE_BYTES, allow_symlink=False)
    if not isinstance(data, dict):
        return {}
    saved = {
        path: [entry for entry in entries if _valid(entry)]
        for path, entries in itertools.islice(data.items(), _MAX_TOTAL)
        if isinstance(entries, list) and _is_project_file(root, path)
    }
    return _within_limits({path: entries for path, entries in saved.items() if entries})


def write_saved(file: pathlib.Path, data: dict[str, list[dict]]) -> None:
    if file.is_symlink():
        raise OSError(f"{file} is a symlink: not writing through it")
    write_atomic(file, json.dumps(data, indent=1) + "\n")
