"""Breakpoints per file: 0-based lines, as the editor counts them. Each holds what the user set
(a condition, a hit count, a log message, whether it is on) and what the adapter said of it
(verified, and why not). Observers hear a file's lines after each change; any thread."""

import dataclasses
import functools
import json
import logging
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.files import write_atomic

_LOGGER = logging.getLogger(__name__)

_FIELDS = {"condition": "", "hit_condition": "", "log_message": "", "enabled": True}
_SAVED_NAMES = {"condition": "condition", "hit_condition": "hitCondition", "log_message": "logMessage", "enabled": "enabled"}


@dataclass(frozen=True)
class Breakpoint:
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
        """The file's lines are now `lines` (an edit moved some, or a dot was clicked)."""
        self.set_marks(path, [(line, None) for line in set(lines)])

    def set_marks(self, path: str, marks: list[tuple[int, str | None]]) -> None:
        """The file's dots are now `marks` (line, gutter kind; None: any), as the editor reports
        them after an edit: each is matched to a breakpoint it had, which keeps its fields."""
        new = sorted(marks)
        with self._lock:
            old = self._marks.get(path, {})
            if [line for line, _kind in new] == sorted(old):
                return
            self._store(path, _carried(old, new))
        self._notify(path)

    def edit(self, path: str, line: int, **fields) -> Breakpoint:
        """Sets the given fields (condition, hit_condition, log_message, enabled) of the
        breakpoint on a line, making it when there is none."""
        unknown = fields.keys() - _FIELDS.keys()
        if unknown:
            raise TypeError(f"no breakpoint field {sorted(unknown)[0]!r}")
        with self._lock:
            old = self._marks.get(path, {})
            changed = dataclasses.replace(old.get(line, Breakpoint()), **fields)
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
            self._marks = {path: _loaded(entries) for path, entries in data.items() if entries}
            touched = before | set(self._marks)
        for path in sorted(touched):
            self._notify(path)

    def observe(self, callback: Callable[[str, list[int]], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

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


_UNMATCHED = 5000  # a new dot with no old one costs more than any other choice
_KIND_MISMATCH = 1000
_NEW_SHIFT = 100  # an edit moves the dots after it by one amount: a different one costs


def _carried(old: dict[int, Breakpoint], new: list[tuple[int, str | None]]) -> dict[int, Breakpoint]:
    """The breakpoints on the new dots. An edit keeps the dots in order, so the new ones are
    some of the old ones, moved: they are matched in order, each keeping its fields; a dot with
    no match is a plain breakpoint."""
    olds = sorted(old)
    matched = _alignment(olds, [old[line].kind for line in olds], new)
    return {line: old[olds[was]] if was is not None else Breakpoint() for (line, _kind), was in zip(new, matched)}


def _alignment(olds: list[int], kinds: list[str], new: list[tuple[int, str | None]]) -> list[int | None]:
    """For each new dot, the index of the old one it is, or None. As many as before: in order.
    Otherwise (a dot went with its line) the cheapest order-keeping match: of the same kind, with
    the fewest changes of shift (dots before an edit stay, dots after it all move alike), then
    the least shift."""
    if len(olds) == len(new):
        return list(range(len(new)))

    @functools.cache
    def best(j: int, i: int, previous: int) -> tuple[int, tuple[int | None, ...]]:
        if j == len(new):
            return 0, ()
        skipped, rest = best(j + 1, i, previous)
        options = [(skipped + _UNMATCHED, (None, *rest))]
        line, kind = new[j]
        for k in range(i, len(olds)):
            shift = line - olds[k]
            own = (_KIND_MISMATCH if kind is not None and kind != kinds[k] else 0) + abs(shift)
            own += 0 if shift == previous else _NEW_SHIFT
            then, rest = best(j + 1, k + 1, shift)
            options.append((own + then, (k, *rest)))
        return min(options, key=lambda option: option[0])

    return list(best(0, 0, 0)[1])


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


def read_saved(file: pathlib.Path, root: pathlib.Path) -> dict[str, list[dict]]:
    """The saved breakpoints, less the files that are gone; nothing when the file is missing or broken."""
    if file.is_symlink():
        _LOGGER.warning("not reading the saved breakpoints: %s is a symlink", file)
        return {}
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        saved = {
            path: [entry for entry in entries if _valid(entry)]
            for path, entries in data.items()
            if (root / path).exists() and isinstance(entries, list)
        }
        return {path: entries for path, entries in saved.items() if entries}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, TypeError):
        _LOGGER.warning("ignoring the saved breakpoints in %s", file, exc_info=True)
        return {}


def write_saved(file: pathlib.Path, data: dict[str, list[dict]]) -> None:
    if file.is_symlink():
        raise OSError(f"{file} is a symlink: not writing through it")
    write_atomic(file, json.dumps(data, indent=1) + "\n")
