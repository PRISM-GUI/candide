"""Which functions and classes a git diff touches."""

import bisect
import re
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.code_model import Symbol
from candide.core.files import unescaped

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
DEFINITION_KINDS = frozenset({"function", "method", "constructor", "class", "interface", "struct", "enum"})


@dataclass(frozen=True)
class Hunk:
    """A changed block, 0-based lines. A count of 0 puts the start on the line after the gap."""

    path: str
    new_start: int
    new_count: int
    old_start: int
    old_count: int


@dataclass(frozen=True)
class Changed:
    symbol: Symbol | None  # None for a definition the diff deleted
    path: str
    deleted: bool
    name: str


def parse_hunks(diff_text: str) -> list[Hunk]:
    """The hunks of `git diff -U0` output.

    File headers are read only between "diff --git" and a file's first hunk, and a hunk's body
    is skipped by its line counts (exact with -U0), so a body line like "--- x" is never a header.
    """
    hunks: list[Hunk] = []
    path = ""
    in_header = False
    lines = iter(diff_text.splitlines())
    for line in lines:
        if line.startswith("diff --git "):
            in_header, path = True, ""
        elif in_header and line.startswith("--- "):
            path = path or _strip(line[4:])
        elif in_header and line.startswith("+++ "):
            path = _strip(line[4:]) if line[4:] != "/dev/null" else path
        elif match := _HUNK.match(line):
            in_header = False
            hunk = _hunk(path, match)
            hunks.append(hunk)
            _skip_body(lines, hunk.old_count + hunk.new_count)
    return hunks


def _skip_body(lines, count: int) -> None:
    while count:
        line = next(lines, None)
        if line is None:
            return
        count -= not line.startswith("\\")


def symbols_touched(
    hunks: list[Hunk],
    symbols_of: Callable[[str], list[Symbol]],
    old_names: Callable[[Hunk], list[str]],
    stop: Callable[[], bool] = lambda: False,
) -> list[Changed]:
    """The definitions each hunk changes or deletes, each once. `stop()` is asked before each
    hunk: when it says True the changes found so far are returned."""
    found: dict[Changed, None] = {}
    bounds = _bounds(hunks)
    indexes: dict[str, _Index] = {}
    for hunk in hunks:
        if stop():
            break
        if hunk.path not in indexes:
            indexes[hunk.path] = _Index(symbols_of(hunk.path), *bounds[hunk.path])
        for change in _touched_by(hunk, indexes[hunk.path], old_names):
            found[change] = None
    return list(found)


def _bounds(hunks: list[Hunk]) -> dict[str, tuple[int, int]]:
    """The first and last line any hunk of each file looks at."""
    lines: dict[str, tuple[int, int]] = {}
    for hunk in hunks:
        first, last = lines.get(hunk.path, (hunk.new_start - 1, hunk.new_start))
        lines[hunk.path] = (
            min(first, hunk.new_start - 1),
            max(last, hunk.new_start + hunk.new_count),
        )
    return lines


def _strip(name: str) -> str:
    name = unescaped(name.removesuffix("\t").strip('"'))
    return name[2:] if name[:2] in ("a/", "b/") else name


def _hunk(path: str, match: re.Match) -> Hunk:
    old_start, old_count, new_start, new_count = (
        int(value) if value is not None else 1 for value in match.groups()
    )
    return Hunk(
        path,
        new_start - 1 if new_count else new_start,
        new_count,
        old_start - 1 if old_count else old_start,
        old_count,
    )


class _Index:
    """The definitions of one file in start order (outer before inner), the innermost one on each
    line between `low` and `high`, and each one's enclosing definition: built once per file, so
    a hunk costs its own lines, not the number of definitions."""

    def __init__(self, symbols: list[Symbol], low: int, high: int):
        spans = {id(s): _span(s) for s in _definitions(symbols)}
        self.symbols = sorted(_definitions(symbols), key=lambda s: (spans[id(s)][0], -spans[id(s)][1]))
        self.spans = [spans[id(s)] for s in self.symbols]
        self.starts = [start for start, _ in self.spans]
        self.parent: list[int | None] = []
        self.innermost: dict[int, int] = {}
        enclosing: list[int] = []
        for i, (start, end) in enumerate(self.spans):
            while enclosing and end > self.spans[enclosing[-1]][1]:
                enclosing.pop()
            self.parent.append(enclosing[-1] if enclosing else None)
            enclosing.append(i)
            for line in range(max(start, low), min(end, high) + 1):
                painted = self.innermost.get(line)
                if painted is None or self.spans[painted] != (start, end):
                    self.innermost[line] = i


def _touched_by(hunk: Hunk, index: _Index, old_names: Callable[[Hunk], list[str]]) -> list[Changed]:
    if hunk.new_count == 0:
        deleted = [Changed(None, hunk.path, True, name) for name in old_names(hunk)]
        return deleted or _around_a_gap(hunk, index)
    last = hunk.new_start + hunk.new_count
    hit = dict.fromkeys(index.innermost[l] for l in range(hunk.new_start, last) if l in index.innermost)
    outer = _covered_outermost(index, hunk.new_start, last)
    kept = [i for i in hit if not _inside_one_of(index.spans[i], outer)]
    return _changed(hunk.path, [index.symbols[i] for i in kept])


def _covered_outermost(index: _Index, first: int, stop: int) -> list[tuple[int, int]]:
    """Spans of the definitions lying wholly in [first, stop) that no other such definition holds."""
    outer: list[tuple[int, int]] = []
    for j in range(bisect.bisect_left(index.starts, first), len(index.spans)):
        start, end = index.spans[j]
        if start >= stop:
            break
        if end < stop and not (outer and end <= outer[-1][1]):
            outer.append((start, end))
    return outer


def _inside_one_of(span: tuple[int, int], outer: list[tuple[int, int]]) -> bool:
    i = bisect.bisect_right([start for start, _ in outer], span[0]) - 1
    return i >= 0 and outer[i][1] >= span[1] and outer[i] != span


def _around_a_gap(hunk: Hunk, index: _Index) -> list[Changed]:
    """A deletion inside one body: only a symbol holding the lines on both sides is touched."""
    i = index.innermost.get(hunk.new_start - 1)
    while i is not None and not index.spans[i][0] <= hunk.new_start <= index.spans[i][1]:
        i = index.parent[i]
    return _changed(hunk.path, [index.symbols[i]] if i is not None else [])


def _changed(path: str, symbols: list[Symbol]) -> list[Changed]:
    return [Changed(s, path, False, s.name) for s in symbols]


def _definitions(symbols: list[Symbol]) -> list[Symbol]:
    return [s for s in symbols if s.kind in DEFINITION_KINDS]


def _span(symbol: Symbol) -> tuple[int, int]:
    """First and last line; an LSP end at column 0 of a later line is exclusive."""
    extent = symbol.extent or symbol.location.range
    ends_before = extent.end.character == 0 and extent.end.line > extent.start.line
    return extent.start.line, extent.end.line - ends_before


_KEYWORD_HEADER = re.compile(r"^\s*(?:async\s+def|def|class|struct|enum|interface|fn|function)\s+(\w+)")
_CONTROL = frozenset({"if", "for", "while", "switch", "catch", "return", "else", "do"})
_TYPE_TOKEN = re.compile(r"[\w:<>,~*&]+")
_QUALIFIED_END = re.compile(r"\)[\w\s]*\{?$")
_MAX_LINE = 500


def _c_function_name(line: str) -> str | None:
    """`type name(...) [qualifiers] [{` without a semicolon: the name; plain str ops and
    single-class patterns, so a hostile line cannot backtrack (and a long one is skipped)."""
    if len(line) > _MAX_LINE:
        return None
    head, paren, _ = line.strip().partition("(")
    tokens = head.split()
    if not paren or not tokens or tokens[0] in _CONTROL:
        return None
    if not all(_TYPE_TOKEN.fullmatch(token) for token in tokens):
        return None
    if len(tokens) < 2 and "::" not in tokens[0]:
        return None
    if not _QUALIFIED_END.search(line.strip()):
        return None
    name = re.search(r"\w+$", tokens[-1])
    return name.group(0) if name else None


def deleted_definitions(old_text: str | None, hunk: Hunk) -> list[str]:
    """Names of the definitions whose header line the hunk removed, read from the old text.

    simplify: a regex over the removed lines (def/class-like keywords, or a C-style `type name(...) {`),
    not a parse; a header split over lines, or a macro-built one, is missed. Upgrade: ask the language
    server for the old text's symbols.
    """
    removed = (old_text or "").splitlines()[hunk.old_start : hunk.old_start + hunk.old_count]
    names = (_keyword_name(line) or _c_function_name(line) for line in removed)
    return [name for name in names if name]


def _keyword_name(line: str) -> str | None:
    match = _KEYWORD_HEADER.match(line) if len(line) <= _MAX_LINE else None
    return match.group(1) if match else None
