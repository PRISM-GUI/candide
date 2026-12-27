"""The changes clang-tidy itself proposes for what it found: read from the YAML it exports, then made on a text as it is now."""

from __future__ import annotations

import os
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from itertools import accumulate, pairwise
from typing import NamedTuple

from candide.core.tidy_cleanup import Removed, without_orphans

MOST_BYTES = 8_000_000  # more than clang-tidy writes for a project it read


class Hunk(NamedTuple):
    """Whole lines and what changes in them. They are found again by which of the same lines of the file they were."""

    path: str
    old: str  # one line or more joined by "\n", without the "\n" that ends the last one
    changes: tuple[tuple[int, int, str], ...]  # what replaces which letters of `old`: from, to (not included), the text
    nth: int  # from 0
    of: int  # how many of the file's lines are the same
    above: str | None  # the line before them, None at the start of the file
    below: str | None
    alone: bool  # no other of them stood between such lines


class Fix(NamedTuple):
    """A problem, where it is (line and column from 0, in bytes), and the hunks clang-tidy would change."""

    check: str
    path: str
    line: int
    column: int
    hunks: tuple[Hunk, ...]


class _Change(NamedTuple):
    """One replacement, in the bytes of its file as clang-tidy read it."""

    path: str
    offset: int
    length: int
    text: str


def read(yaml_text: str, text_of: Callable[[str], bytes | None]) -> list[Fix]:
    """The fixes an export names, whole lines of the files as `text_of` has them now; those that name no replacement, one out
    of its file, or replacements that touch each other are left out."""
    if len(yaml_text) > MOST_BYTES:
        return []
    diagnostics = _yaml(yaml_text).get("Diagnostics")
    files = _Files(text_of)
    fixes = []
    for diagnostic in diagnostics if isinstance(diagnostics, list) else []:
        if isinstance(diagnostic, dict) and (fix := _fix(diagnostic, files)) is not None:
            fixes.append(fix)
    return fixes


class Made(NamedTuple):
    texts: dict[str, str]  # by path, those of the files that changed, as they become
    done: list[int]  # which of the fixes were made
    left: int  # how many were not: their lines changed since, or another fix changes the same letters
    added: dict[str, list[tuple[int, int]]]  # by path: from which line on, and how many lines were added there

    def line_now(self, path: str, line: int) -> int:
        """Where a line of the text before is, both from 0."""
        return line + sum(count for start, count in self.added.get(path, ()) if start < line)


def made(fixes: Sequence[Fix], text_of: Callable[[str], str]) -> Made:
    """All of them on the texts as they are now; a fix is made whole or left. ValueError and OSError of `text_of`: of a file
    whose fixes are left."""
    files: dict[str, _Changed] = {}
    done = []
    for index, fix in enumerate(fixes):
        try:
            for hunk in fix.hunks:
                if hunk.path not in files:
                    files[hunk.path] = _Changed(text_of(hunk.path))
            wanted = [(files[hunk.path], span) for hunk in fix.hunks for span in files[hunk.path].spans_of(hunk)]
        except (OSError, ValueError):
            continue
        again = all(span in file.spans for file, span in wanted)
        if again or all(file.takes(span) for file, span in wanted):
            for file, span in wanted:
                file.add(span)
            done.append(index)
    changed = {path: file for path, file in files.items() if file.spans}
    return Made({path: file.made() for path, file in changed.items()}, done, len(fixes) - len(done), {path: file.added() for path, file in changed.items()})


class _Changed:
    """A text, and what fixes change of it, all named by its letters as they were."""

    def __init__(self, text: str):
        self._text = text
        self._lines = _Lines(text.split("\n"))
        self._starts = [0, *accumulate(len(line) + 1 for line in self._lines.lines)]
        self.spans: list[tuple[int, int, str]] = []  # in their order, none touches another

    def spans_of(self, hunk: Hunk) -> list[tuple[int, int, str]]:
        at = self._starts[self._lines.found(hunk)]
        return [(at + start, at + end, said) for start, end, said in hunk.changes]

    def takes(self, span: tuple[int, int, str]) -> bool:
        """What two fixes both say is done once, but for an insertion: each of two "}" is needed, only a second #include is not."""
        start, end, said = span
        at = bisect_left(self.spans, span)
        if at < len(self.spans) and self.spans[at] == span:
            return end > start or said.lstrip().startswith("#include")
        beside = self.spans[max(0, at - 1) : at + 1]
        return all(other[0] != start and (other[1] <= start or end <= other[0]) for other in beside)

    def add(self, span: tuple[int, int, str]) -> None:
        at = bisect_left(self.spans, span)
        if self.spans[at : at + 1] != [span]:
            self.spans.insert(at, span)

    def made(self) -> str:
        pieces, removed, last, length = [], [], 0, 0
        for start, end, said in self.spans:
            pieces += [self._text[last:start], said]
            length += start - last + len(said)
            if not said.strip() and (was := self._text[start:end].strip()):
                removed.append(Removed(length, was[-1] in ")}"))
            last = end
        return without_orphans("".join([*pieces, self._text[last:]]), removed)

    def added(self) -> list[tuple[int, int]]:
        counts = ((bisect_right(self._starts, end) - 1, said.count("\n") - self._text.count("\n", start, end)) for start, end, said in self.spans)
        return [(line, count) for line, count in counts if count]


class _Lines:
    """The lines of a file, and where some of them are."""

    def __init__(self, lines: list[str]):
        self.lines = lines
        self._at: dict[str, list[int]] = {}
        self._same: dict[str, list[int]] = {}
        for number, line in enumerate(lines):
            self._at.setdefault(line, []).append(number)

    def same(self, old: str) -> list[int]:
        """Where these lines are, each time."""
        if old not in self._same:
            wanted = old.split("\n")
            self._same[old] = [at for at in self._at.get(wanted[0], ()) if self.lines[at : at + len(wanted)] == wanted]
        return self._same[old]

    def beside(self, at: int, old: str) -> tuple[str | None, str | None]:
        after = at + old.count("\n") + 1
        return self.lines[at - 1] if at else None, self.lines[after] if after < len(self.lines) else None

    def found(self, hunk: Hunk) -> int:
        """Never one that is only the same as it: ValueError when that cannot be told."""
        same = self.same(hunk.old)
        if len(same) == hunk.of and 0 <= hunk.nth < len(same):
            return same[hunk.nth]
        between = [at for at in same if self.beside(at, hunk.old) == (hunk.above, hunk.below)]
        if len(between) != 1 or not hunk.alone:
            raise ValueError("its lines changed")
        return between[0]


def fix_of(data: object) -> Fix | None:
    """A fix as a fact's data gives it once JSON read it back, when it is one."""
    try:
        check, path, line, column, hunks = data
        return Fix(str(check), str(path), int(line), int(column), tuple(map(_hunk_of, hunks)))
    except (IndexError, TypeError, ValueError):
        return None


def _hunk_of(data) -> Hunk:
    path, old, changes, nth, of, above, below, alone = data
    kept = tuple((int(start), int(end), str(said)) for start, end, said in changes)
    if any(not 0 <= start <= end <= len(old) for start, end, _said in kept):
        raise ValueError("a change out of its lines")
    return Hunk(str(path), str(old), kept, int(nth), int(of), above, below, bool(alone))


def _yaml(text: str) -> dict:
    import yaml  # only where an export is read: a program that fixes nothing has no use for it

    try:
        said = yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except yaml.YAMLError:
        return {}
    return said if isinstance(said, dict) else {}


def _fix(diagnostic: dict, files: _Files) -> Fix | None:
    message = diagnostic.get("DiagnosticMessage")
    folder = _said(diagnostic.get("BuildDirectory"))
    if not isinstance(message, dict):
        return None
    path, offset = _absolute(message.get("FilePath"), folder), _number(message.get("FileOffset"))
    changes = _changes(message.get("Replacements"), folder)
    if path is None or offset is None or not changes or _clash(changes):
        return None
    hunks, place = _hunks(changes, files), files.place(path, offset)
    if hunks is None or place is None:
        return None
    line, column = place
    return Fix(_said(diagnostic.get("DiagnosticName")), path, line, column, tuple(hunks))


def _changes(replacements: object, folder: str) -> list[_Change]:
    """Those clang-tidy would make, [] when one of them says no place: the fix is then of no use."""
    if not isinstance(replacements, list):
        return []
    changes = []
    for each in replacements:
        if not isinstance(each, dict):
            return []
        path = _absolute(each.get("FilePath"), folder)
        offset, length = _number(each.get("Offset")), _number(each.get("Length"))
        if path is None or offset is None or length is None:
            return []
        changes.append(_Change(path, offset, length, _said(each.get("ReplacementText"))))
    return changes


def _clash(changes: list[_Change]) -> bool:
    ordered = sorted(changes, key=lambda change: (change.path, change.offset, change.length))
    return any(one.path == other.path and (one.offset == other.offset or one.offset + one.length > other.offset) for one, other in pairwise(ordered))


def _hunks(changes: list[_Change], files: _Files) -> list[Hunk] | None:
    """One hunk for those that touch the same line, or lines that touch; None when one is not in a file that was read."""
    hunks = []
    for path, some in _by_path(changes):
        found = _hunks_of_file(path, some, files)
        if found is None:
            return None
        hunks += found
    return hunks


def _hunks_of_file(path: str, changes: list[_Change], files: _Files) -> list[Hunk] | None:
    data, starts = files.read(path), files.starts(path)
    if data is None or starts is None:
        return None
    if any(change.offset < 0 or change.length < 0 or change.offset + change.length > len(data) for change in changes):
        return None
    groups: list[list] = []
    for change in sorted(changes, key=lambda change: (change.offset, change.length)):
        first = bisect_right(starts, change.offset) - 1
        last = bisect_right(starts, change.offset + change.length - 1) - 1 if change.length else first
        if groups and first <= groups[-1][1] + 1:
            groups[-1][1] = max(groups[-1][1], last)
            groups[-1][2].append(change)
        else:
            groups.append([first, last, [change]])
    lines = files.lines(path)
    return [_hunk(path, data, starts, lines, first, last, some) for first, last, some in groups]


def _hunk(path: str, data: bytes, starts: list[int], lines: _Lines, first: int, last: int, changes: list[_Change]) -> Hunk:
    start = starts[first]

    def letters(offset: int) -> int:
        return len(_decode(data[start:offset]))

    old = "\n".join(lines.lines[first : last + 1])
    changed = tuple((letters(each.offset), letters(each.offset + each.length), each.text.replace("\r\n", "\n")) for each in changes)
    same, beside = lines.same(old), lines.beside(first, old)
    alone = sum(lines.beside(at, old) == beside for at in same) == 1
    return Hunk(path, old, changed, bisect_left(same, first), len(same), *beside, alone)


def _decode(data: bytes) -> str:
    """Each line as the editor has it, whatever the file ends its lines with: its "\r" belongs to the ending."""
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").removesuffix("\r")


def _by_path(items) -> list[tuple[str, list]]:
    by_path: dict[str, list] = {}
    for item in items:
        by_path.setdefault(item.path, []).append(item)
    return list(by_path.items())


def _absolute(path: object, folder: str) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(folder, path))


def _number(value: object) -> int | None:
    try:
        return int(value) if not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


def _said(value: object) -> str:
    return "" if value is None else str(value)


class _Files:
    """The files an export names, each read once: a header is named again by each file that includes it."""

    def __init__(self, text_of: Callable[[str], bytes | None]):
        self._text_of = text_of
        self._read: dict[str, bytes | None] = {}
        self._starts: dict[str, list[int] | None] = {}
        self._lines: dict[str, _Lines] = {}

    def read(self, path: str) -> bytes | None:
        if path not in self._read:
            try:
                self._read[path] = self._text_of(path)
            except OSError:
                self._read[path] = None
        return self._read[path]

    def starts(self, path: str) -> list[int] | None:
        """Where each line begins, in bytes, the last one being the empty line after a last "\n"."""
        if path not in self._starts:
            data = self.read(path)
            self._starts[path] = None if data is None else [0, *(at + 1 for at, letter in enumerate(data) if letter == 10)]
        return self._starts[path]

    def lines(self, path: str) -> _Lines:
        if path not in self._lines:
            self._lines[path] = _Lines(_decode(self.read(path) or b"").split("\n"))
        return self._lines[path]

    def place(self, path: str, offset: int) -> tuple[int, int] | None:
        """The line and column, in bytes, of a place of the file; None outside it."""
        data, starts = self.read(path), self.starts(path)
        if data is None or starts is None or not 0 <= offset <= len(data):
            return None
        line = bisect_right(starts, offset) - 1
        return line, offset - starts[line]
