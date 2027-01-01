"""The Problems panel: every problem known in the project, by file, the open file first, with what its compiler notes elsewhere
about it below; the warnings of the libraries kept
in the project under one row at the end. Lines and columns are shown from 1, as the editor numbers them."""

from __future__ import annotations

import pathlib
import re
from collections import Counter
from collections.abc import Callable

from prism import icons

from candide.core.facts import Fact
from candide.core.told_once import times, told_once
from candide.core.workspace import is_vendored

# Nerd Font glyphs, like the file icons.
_ICONS = {"error": icons.error, "warning": icons.warning}
_INFO = icons.info
_RANK = {"error": 0, "warning": 1}
_LIBRARIES = "\0libraries"  # the row for the warnings of others' code, where a file has its path
_NOTE = re.compile(r"^(?P<path>(?:[A-Za-z]:)?[^:\n]+):(?P<line>\d+):(?P<column>\d+): (?P<said>.*)$", re.DOTALL)
_PER_FILE = 2000  # a file with more shows its errors first, and says how many it has


def severity(fact: Fact) -> str:
    return (fact.data or {}).get("severity") or ""


def cell_of(fact: Fact) -> int | None:
    """Of a notebook, from 1: the problem's lines are counted in it."""
    return (fact.data or {}).get("cell")


def _place(fact: Fact) -> str:
    start, cell = fact.location.range.start, cell_of(fact)
    return f"{f'cell {cell}, ' if cell else ''}{start.line + 1}:{start.character + 1}"


def problem_line(path: str, fact: Fact) -> str:
    """For the clipboard; consoles and other tools read it as a place in the file."""
    return f"{path}{', ' if cell_of(fact) else ':'}{_place(fact)}: {severity(fact) or 'note'}: {_one_line(fact.message)}"


def count_text(facts: list[Fact]) -> str:
    """For the status bar: "2 errors, 1 warning", or "" when there is neither."""
    counts = Counter(map(severity, facts))
    return ", ".join(
        f"{counts[name]} {name}{'s' if counts[name] != 1 else ''}" for name in _RANK if counts[name]
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _worst(facts: list[Fact]) -> int:
    return min(_RANK.get(severity(fact), 2) for fact in facts)


def _spot(fact: Fact) -> tuple[str, int, int, int]:
    start = fact.location.range.start
    return fact.location.path, cell_of(fact) or 0, start.line, start.character


def _notes(fact: Fact | None) -> list[str]:
    return (fact.data or {}).get("notes") or [] if fact else []


def _where_and_what(path: str, line: int, said: str) -> str:
    """A note by where it is, from 1, and what it says: not its column, which a compiler and a server count
    from another one."""
    return f"{path}:{line + 1}: {_one_line(said).removeprefix('note: ')}"


def _named_by_their_error(facts: list[Fact]) -> set[str]:
    """What the errors of these facts say of a note of theirs, as `_where_and_what` gives it."""
    named = set()
    for fact in facts:
        for said in _notes(fact):
            place = _NOTE.match(said)
            if place is not None:
                named.add(_where_and_what(place["path"], int(place["line"]) - 1, place["said"]))
    return named


def _is_note(fact: Fact) -> bool:
    return severity(fact) not in ("error", "warning")


def _without_notes(facts: list[Fact], named: set[str]) -> list[Fact]:
    """A note that an error names in its data is a row under it: it is no row of its own, unless no error says
    it (a hint of a server, for one). `named`: what the errors of all files say, a note being often in a header."""
    return [
        fact
        for fact in facts
        if not _is_note(fact)
        or _where_and_what(fact.location.path, fact.location.range.start.line, fact.message) not in named
    ]


class ProblemsTree:
    """A PRISM TreeSource: a row per file, its problems under it. A row keeps its id while the
    panel changes, so what the user folded stays folded."""

    def __init__(self) -> None:
        self.open: Callable[[Fact], None] = lambda fact: None
        self.open_place: Callable[[str, int], None] = lambda path, line: None  # of a note, the line from 0
        self._told: dict[str, list[Fact]] = {}  # of each file, each once
        self._named: dict[str, set[str]] = {}  # the notes its errors tell
        self._facts: dict[str, list[Fact]] = {}  # the rows
        self._totals: dict[str, int] = {}  # of each file, shown or not
        self._order: list[str] = []
        self._others: list[str] = []  # the libraries' files, with warnings only
        self._current: str | None = None
        self._ids: dict[tuple[str, int, int], int] = {}
        self._keys: list[tuple[str, int, int]] = []  # id -> (path, the problem's index; -1: the file, its note's; -1: itself)

    def set_all(self, facts: list[Fact]) -> None:
        by_path: dict[str, list[Fact]] = {}
        for fact in facts:
            by_path.setdefault(fact.location.path, []).append(fact)
        self.set_files({**{path: [] for path in self._told}, **by_path})

    def set_file(self, path: str, facts: list[Fact]) -> None:
        self.set_files({path: facts})

    def set_files(self, facts_by_path: dict[str, list[Fact]]) -> None:
        before = self._all_named()
        for path, facts in facts_by_path.items():
            for kept in (self._told, self._named, self._facts):
                kept.pop(path, None)
            if facts:
                self._told[path] = told_once(facts)
                self._named[path] = _named_by_their_error(self._told[path])
        named = self._all_named()
        changed = set(facts_by_path)
        if named != before:
            changed |= {path for path, facts in self._told.items() if any(map(_is_note, facts))}
        for path in changed & self._told.keys():
            self._facts.pop(path, None)
            if rows := self._sorted(path, _without_notes(self._told[path], named)):
                self._facts[path] = rows
        self._sort()

    def _all_named(self) -> set[str]:
        return set().union(*self._named.values())

    def errors(self, paths: list[str]) -> dict[str, int]:
        """How many each of `paths` has."""
        return {path: sum(severity(fact) == "error" for fact in self._facts.get(path, [])) for path in paths}

    def has_errors(self) -> bool:
        return any(severity(fact) == "error" for facts in self._facts.values() for fact in facts)

    def set_current(self, path: str | None) -> None:
        self._current = path
        self._sort()

    def files(self) -> list[int]:
        return [self._id(path, -1) for path in self._order]

    def all(self) -> list[Fact]:
        """Those of the project's own files, and any error."""
        return [fact for path in self._order for fact in self._facts[path]]

    def step(self, here: tuple[str, int, int, int], forward: bool) -> Fact | None:
        """The next error after `here` (a path, a notebook's cell or 0, a line, a character), going round; a warning when
        there is no error."""
        facts = self.all()
        errors = [fact for fact in facts if severity(fact) == "error"]
        order = sorted(errors or [fact for fact in facts if severity(fact) == "warning"], key=_spot, reverse=not forward)
        return next((fact for fact in order if (_spot(fact) > here if forward else _spot(fact) < here)), order[0] if order else None)

    def text(self) -> str:
        return "\n".join(problem_line(fact.location.path, fact) for fact in self.all())

    def text_of(self, node: int) -> str:
        path, index, _note = self._keys[node]
        if path == _LIBRARIES:
            return "\n".join(problem_line(other, fact) for other in self._others for fact in self._facts[other])
        facts = self._facts.get(path, [])
        return "\n".join(problem_line(path, fact) for fact in (facts if index < 0 else facts[index : index + 1]))

    def _sorted(self, path: str, facts: list[Fact]) -> list[Fact]:
        def place(fact: Fact) -> tuple[int, int, int]:
            return cell_of(fact) or 0, fact.location.range.start.line, fact.location.range.start.character

        self._totals[path] = len(facts)
        if len(facts) > _PER_FILE:
            facts = sorted(facts, key=lambda fact: (severity(fact) != "error", place(fact)))[:_PER_FILE]
        return sorted(facts, key=place)

    def _sort(self) -> None:
        order = sorted(self._facts, key=lambda path: (path != self._current, _worst(self._facts[path]), path.lower()))
        self._others = [path for path in order if path != self._current and is_vendored(path) and _worst(self._facts[path]) > 0]
        others = set(self._others)
        self._order = [path for path in order if path not in others]

    def _id(self, path: str, index: int, note: int = -1) -> int:
        key = (path, index, note)
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._order) + bool(self._others)

    def root_at(self, index: int) -> int:
        return self._id(self._order[index] if index < len(self._order) else _LIBRARIES, -1)

    def child_count(self, node: int) -> int:
        path, index, note = self._keys[node]
        if path == _LIBRARIES:
            return len(self._others)
        return len(self._facts.get(path, ())) if index < 0 else len(_notes(self._fact(node))) if note < 0 else 0

    def child_at(self, node: int, index: int) -> int:
        path, problem, _note = self._keys[node]
        if path == _LIBRARIES:
            return self._id(self._others[index], -1)
        return self._id(path, index) if problem < 0 else self._id(path, problem, index)

    def parent(self, node: int) -> int | None:
        path, index, note = self._keys[node]
        if index >= 0:
            return self._id(path, index if note >= 0 else -1)
        return self._id(_LIBRARIES, -1) if path in self._others else None

    def has_children(self, node: int) -> bool:
        return self.child_count(node) > 0

    def _fact(self, node: int) -> Fact | None:
        path, index, _note = self._keys[node]
        facts = self._facts.get(path, [])
        return facts[index] if 0 <= index < len(facts) else None

    def fact_of(self, node: int) -> Fact | None:
        """The problem a row is; None for a file's row, and for what a compiler noted elsewhere."""
        return None if self._keys[node][2] >= 0 else self._fact(node)

    def _note_of(self, node: int) -> str | None:
        """What the row says of its own when it is a note."""
        note = self._keys[node][2]
        notes = _notes(self._fact(node))
        return notes[note] if 0 <= note < len(notes) else None

    def label(self, node: int) -> str:
        path, index, note = self._keys[node]
        if note >= 0:
            said = self._note_of(node) or ""
            place = _NOTE.match(said)
            return _one_line(f"{pathlib.PurePosixPath(place['path']).name}:{place['line']}  {place['said']}" if place else said)
        if path == _LIBRARIES:
            return f"Libraries kept in the project ({sum(self._totals.get(other, 0) for other in self._others)})"
        if index < 0:
            shown, there = len(self._facts.get(path, ())), self._totals.get(path, 0)
            return f"{pathlib.PurePosixPath(path).name} ({shown if shown == there else f'{shown} of {there}'})"
        fact = self._fact(node)
        if fact is None:
            return ""
        again = f" ({times(fact)} times)" if times(fact) > 1 else ""
        return f"{_place(fact)}  {_one_line(fact.message)}{again}"

    def note(self, node: int) -> str:
        path, index, _note = self._keys[node]
        folder = str(pathlib.PurePosixPath(path).parent)
        return folder if index < 0 and folder != "." else ""

    def _severity(self, node: int) -> str | None:
        """A problem's own; a file's is its worst problem's."""
        path, index, note = self._keys[node]
        if path == _LIBRARIES:
            return "warning"
        if note >= 0:
            return None
        if index >= 0:
            fact = self._fact(node)
            return severity(fact) if fact else None
        facts = self._facts.get(path)
        return next((name for name, rank in _RANK.items() if facts and _worst(facts) == rank), None)

    def icon(self, node: int) -> str:
        return _ICONS.get(self._severity(node), _INFO)

    def tone(self, node: int) -> str:
        found = self._severity(node)
        return found if found in ("error", "warning") else "info"

    def activate(self, node: int) -> None:
        if (place := _NOTE.match(self._note_of(node) or "")) is not None:
            self.open_place(place["path"], int(place["line"]) - 1)
        elif (fact := self._fact(node)) is not None:
            self.open(fact)
