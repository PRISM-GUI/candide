"""Breakpoints per file: 0-based lines, as the editor counts them. Each holds what the user set
(a condition, a hit count, a log message, whether it is on) and what the adapter said of it
(verified, and why not). Observers hear a file's lines after each change; any thread."""

import dataclasses
from dataclasses import dataclass

from candide.core.line_marks import LineMarks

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


class Breakpoints(LineMarks[Breakpoint]):
    def marks(self, path: str) -> list[tuple[int, str]]:
        """(line, gutter kind) of each breakpoint of the file."""
        with self._lock:
            return sorted((line, each.kind) for line, each in self._marks.get(path, {}).items())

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

    def _new(self) -> Breakpoint:
        return Breakpoint(id=next(self._ids))

    def _saved(self, line: int, each: Breakpoint) -> dict:
        return _saved(line, each)

    def _loaded(self, entries: list[dict]) -> dict[int, Breakpoint]:
        return {line: dataclasses.replace(each, id=next(self._ids)) for line, each in _loaded(entries).items()}


def _saved(line: int, each: Breakpoint) -> dict:
    return {"line": line, **{_SAVED_NAMES[name]: getattr(each, name) for name, default in _FIELDS.items() if getattr(each, name) != default}}


_TYPES = {"line": int, "condition": str, "hitCondition": str, "logMessage": str, "enabled": bool}


def is_valid(entry) -> bool:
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
