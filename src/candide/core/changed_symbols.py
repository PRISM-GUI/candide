"""Which functions and classes a git diff touches."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.code_model import Symbol

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_DEFINITIONS = frozenset({"function", "method", "constructor", "class", "interface", "struct", "enum"})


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
) -> list[Changed]:
    """The definitions each hunk changes or deletes, each once."""
    found: dict[Changed, None] = {}
    for hunk in hunks:
        for change in _touched_by(hunk, symbols_of(hunk.path), old_names):
            found[change] = None
    return list(found)


def _strip(name: str) -> str:
    name = name.removesuffix("\t").strip('"')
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


def _touched_by(
    hunk: Hunk, symbols: list[Symbol], old_names: Callable[[Hunk], list[str]]
) -> list[Changed]:
    if hunk.new_count == 0:
        deleted = [Changed(None, hunk.path, True, name) for name in old_names(hunk)]
        return deleted or _around_a_gap(hunk, symbols)
    lines = range(hunk.new_start, hunk.new_start + hunk.new_count)
    return _changed(hunk.path, _outermost_whole(_innermost_per_line(symbols, lines), symbols, lines))


def _around_a_gap(hunk: Hunk, symbols: list[Symbol]) -> list[Changed]:
    """A deletion inside one body: only a symbol holding the lines on both sides is touched."""
    both = [s for s in _definitions(symbols) if _holds(s, hunk.new_start - 1) and _holds(s, hunk.new_start)]
    return _changed(hunk.path, [min(both, key=_height)] if both else [])


def _changed(path: str, symbols: list[Symbol]) -> list[Changed]:
    return [Changed(s, path, False, s.name) for s in symbols]


def _definitions(symbols: list[Symbol]) -> list[Symbol]:
    return [s for s in symbols if s.kind in _DEFINITIONS]


def _span(symbol: Symbol) -> tuple[int, int]:
    """First and last line; an LSP end at column 0 of a later line is exclusive."""
    extent = symbol.extent or symbol.location.range
    ends_before = extent.end.character == 0 and extent.end.line > extent.start.line
    return extent.start.line, extent.end.line - ends_before


def _height(symbol: Symbol) -> int:
    start, end = _span(symbol)
    return end - start


def _holds(symbol: Symbol, line: int) -> bool:
    start, end = _span(symbol)
    return start <= line <= end


def _innermost_per_line(symbols: list[Symbol], lines: range) -> list[Symbol]:
    definitions = _definitions(symbols)
    innermost = (
        min(holders, key=_height)
        for line in lines
        if (holders := [s for s in definitions if _holds(s, line)])
    )
    return list(dict.fromkeys(innermost))


def _outermost_whole(
    candidates: list[Symbol], symbols: list[Symbol], lines: range
) -> list[Symbol]:
    """A definition added whole stands for what is inside it."""
    whole = [s for s in _definitions(symbols) if _is_covered(s, lines)]
    return [c for c in candidates if not any(_inside(c, w) for w in whole)]


def _is_covered(symbol: Symbol, lines: range) -> bool:
    start, end = _span(symbol)
    return start >= lines.start and end < lines.stop


def _inside(inner: Symbol, outer: Symbol) -> bool:
    (a, b), (c, d) = _span(inner), _span(outer)
    return inner != outer and c <= a and b <= d and (c, d) != (a, b)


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
