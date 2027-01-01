"""Resolve a diagram box's code anchor and check an arrow against the code, behind a blocking `Lsp` facade."""

from __future__ import annotations

import re
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Protocol

from candide.core.code_model import HierarchyItem, Symbol, Unavailable
from candide.core.location import Location, Position, Range
from candide.core.mermaid import Arrow, Box, is_identifier

WHOLE_FILE = Range(Position(0, 0), Position(10**9, 0))
FAILURES = (Unavailable, TimeoutError, FutureTimeout)
_RESOLVED = ("ok", "ambiguous")


class Lsp(Protocol):
    """Blocking; each call may raise Unavailable or TimeoutError."""

    def has_server(self, path: str) -> bool: ...
    def indexing(self, path: str) -> bool: ...
    def exists(self, path: str) -> bool: ...
    def symbols(self, path: str) -> list[Symbol]: ...
    def workspace_symbols(self, name: str) -> list[Symbol]: ...
    def references(self, at: Location) -> list[Location]: ...
    def supertypes(self, at: Location) -> list[HierarchyItem]: ...
    def definition(self, at: Location) -> list[Location]: ...
    def imports(self, path: str) -> set[str]: ...
    def text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Resolution:
    status: str  # "ok" | "broken" | "ambiguous" | "unanchored" | "unknown"
    location: Location | None = None  # the symbol's name, or line 0 of a file anchor
    ranges: tuple[Location, ...] = ()  # where a use counts: extent(s), or the whole file
    kind: str = ""  # the symbol kind, "file" for a file anchor
    others: tuple[Location, ...] = ()  # the other candidates when ambiguous
    reason: str = ""  # why unknown/broken
    partial: bool = False
    name: str = ""  # the symbol's name, "" for a file anchor


@dataclass(frozen=True)
class ArrowCheck:
    status: str  # "confirmed" | "unconfirmed" | "unknown" | "unchecked"
    reason: str = ""
    partial: bool = False
    named: bool = False  # unknown, but the source's code does name the target


def _failure_reason(error: Exception) -> str:
    message = str(error)
    if isinstance(error, Unavailable):
        return message
    return f"language server timed out: {message}" if message else "language server timed out"


def _matches(symbol: Symbol, parts: list[str]) -> bool:
    if symbol.name != parts[-1]:
        return False
    return len(parts) == 1 or symbol.container == parts[-2]


def _split_name(name: str) -> list[str]:
    return [p for p in re.split(r"::|\.", name) if p]


def _own_range(symbol: Symbol) -> Location:
    return Location(symbol.location.path, symbol.extent or symbol.location.range)


def _contains(r: Range, p: Position) -> bool:
    return (r.start.line, r.start.character) <= (p.line, p.character) < (r.end.line, r.end.character)


def _inside(at: Location, ranges: tuple[Location, ...]) -> bool:
    return any(at.path == r.path and _contains(r.range, at.range.start) for r in ranges)


def _same_start(a: Location, b: Location) -> bool:
    return a.path == b.path and a.range.start == b.range.start


def _definition_ranges(symbol: Symbol, lsp: Lsp) -> tuple[tuple[Location, ...], bool]:
    """The ranges of the definitions elsewhere, and whether the lookup failed (the ranges are then incomplete)."""
    try:
        elsewhere = [d for d in lsp.definition(symbol.location) if not _same_start(d, symbol.location)]
        found = tuple(
            _own_range(s)
            for d in elsewhere
            for s in lsp.symbols(d.path)
            if _same_start(s.location, d)
        )
        return found, False
    except FAILURES:
        return (), True


def _found(candidates: list[Symbol], lsp: Lsp) -> Resolution:
    first = candidates[0]
    elsewhere, incomplete = _definition_ranges(first, lsp)
    others = tuple(s.location for s in candidates[1:])
    status = "ambiguous" if others else "ok"
    return Resolution(
        status, first.location, (_own_range(first), *elsewhere), first.kind, others, name=first.name, partial=incomplete
    )


def _not_found(parts: list[str], where: str, indexing: bool) -> Resolution:
    if indexing:
        return Resolution("unknown", reason=f"{where} is still being indexed", partial=True)
    return Resolution("broken", reason=f'no symbol "{"::".join(parts)}" in {where}')


def _in_file(path: str, name: str, lsp: Lsp) -> Resolution:
    if not lsp.exists(path):
        return Resolution("broken", reason=f"{path} does not exist")
    if not lsp.has_server(path):
        return Resolution("unknown", reason=f"no language server for {path}")
    parts = _split_name(name)
    indexing = lsp.indexing(path)  # asked before too: it may end between the answer and a question after it
    candidates = [s for s in lsp.symbols(path) if _matches(s, parts)]
    return _found(candidates, lsp) if candidates else _not_found(parts, path, indexing or lsp.indexing(path))


def _in_workspace(name: str, lsp: Lsp) -> Resolution:
    parts = _split_name(name)
    indexing = lsp.indexing("")
    candidates = [s for s in lsp.workspace_symbols(parts[-1]) if _matches(s, parts)]
    return _found(candidates, lsp) if candidates else _not_found(parts, "the workspace", indexing or lsp.indexing(""))


def _whole_file(path: str, lsp: Lsp) -> Resolution:
    if not lsp.exists(path):
        return Resolution("broken", reason=f"{path} does not exist")
    start = Location(path, Range(Position(0, 0), Position(0, 0)))
    return Resolution("ok", start, (Location(path, WHOLE_FILE),), "file")


def _resolve_anchor(anchor: str, lsp: Lsp) -> Resolution:
    if not anchor.strip():
        return Resolution("broken", reason="empty anchor")
    path, hash_, name = anchor.partition("#")
    if not hash_:
        return _whole_file(path, lsp)
    if not _split_name(name):
        return Resolution("broken", reason="empty symbol in anchor")
    return _in_file(path, name, lsp) if path else _in_workspace(name, lsp)


def _asked_name(box: Box) -> str:
    """The name a box asks for: the `?` a question ends with is no part of it, so `is_thirsty?` names `is_thirsty`."""
    return box.label.strip().removesuffix("?").strip()


def _named_by_label(box: Box, name: str, lsp: Lsp) -> Resolution:
    """A class of a class diagram is one of the code; a word in a step ("miss") only when a symbol has that name."""
    found = _in_workspace(name, lsp)
    return found if box.is_class or found.status != "broken" else Resolution("unanchored")


def resolve(box: Box, lsp: Lsp) -> Resolution:
    try:
        if box.anchor is not None:
            return _resolve_anchor(box.anchor, lsp)
        name = _asked_name(box)
        if box.is_class or (box.lookup and is_identifier(name)):
            return _named_by_label(box, name, lsp)
        return Resolution("unanchored")
    except FAILURES as e:
        return Resolution("unknown", reason=_failure_reason(e))


def _extends(source: Resolution, target: Resolution, lsp: Lsp) -> bool:
    return any(
        _same_start(item.location, target.location)
        or (target.name != "" and item.name == target.name and item.location.path == target.location.path)
        for item in lsp.supertypes(source.location)
    )


def _imports(source: Resolution, target: Resolution, lsp: Lsp) -> bool:
    return target.location.path in lsp.imports(source.location.path)


def _references(source: Resolution, target: Resolution, lsp: Lsp) -> bool:
    uses = (r for r in lsp.references(target.location) if not _same_start(r, target.location))
    return any(_inside(r, source.ranges) for r in uses)


def _relation_holds(arrow: Arrow, source: Resolution, target: Resolution, lsp: Lsp) -> bool:
    if arrow.kind == "extends":
        return _extends(source, target, lsp)
    if target.kind == "file":
        return _imports(source, target, lsp)
    return _references(source, target, lsp)


def _names(source: Resolution, target: Resolution, lsp: Lsp) -> bool:
    """Whether the source's code has the target's name in it: a call a language server cannot tie to
    the target, such as one through a template parameter."""
    if not target.name:
        return False
    word = re.compile(rf"(?<!\w){re.escape(target.name)}(?!\w)")
    declared = (target.location.path, target.location.range.start.line)
    return any(
        word.search(line) and (part.path, number) != declared
        for part in source.ranges
        for number, line in _lines(part, lsp)
    )


def _lines(part: Location, lsp: Lsp):
    first, last = part.range.start.line, part.range.end.line
    text = "\n".join(lsp.text(part.path).split("\n")[first : last + 1])
    return enumerate(_code_of(text, part.path).split("\n"), first)


# simplify: by the form of the text, so what a macro or a preprocessor line leaves out counts; upgrade with the server's semantic tokens.
_PYTHON = re.compile(
    r"""#[^\n]*|(?P<docs>(?<!\w)[rRbBuU]*(?:\"{3}.*?(?:\"{3}|\Z)|'{3}.*?(?:'{3}|\Z)))|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""", re.DOTALL
)
_LIKE_C = re.compile(r"""//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\\n])*"|'(?:\\[^'\n]+|[^'\\\n])'""", re.DOTALL)


def _code_of(text: str, path: str) -> str:
    """`text` without its comments, nor what strings say; a Python name in one line's quotes stays, which `getattr` may take."""
    python = path.endswith((".py", ".pyi"))

    def left(found: re.Match) -> str:
        says = python and not found[0].startswith("#") and found["docs"] is None
        return found[0] if says else " " + "\n" * found[0].count("\n")

    return (_PYTHON if python else _LIKE_C).sub(left, text)


def _still_indexing(source: Resolution, target: Resolution, lsp: Lsp) -> bool:
    return lsp.indexing(source.location.path) or lsp.indexing(target.location.path)


def _unchecked_reason(arrow: Arrow, source: Resolution, target: Resolution) -> str | None:
    if arrow.kind == "link":
        return "a transition or a relation is not a use in the code"
    if arrow.kind == "indirect":
        return "dotted arrows are not checked"
    for end, resolution in (("source", source), ("target", target)):
        if resolution.status not in _RESOLVED:
            return f"the {end} box is {resolution.status}"
    if arrow.kind != "extends" and target.kind == "file" and source.kind != "file":
        return "a symbol to a file is not checked"
    return None


def check(arrow: Arrow, source: Resolution, target: Resolution, lsp: Lsp) -> ArrowCheck:
    reason = _unchecked_reason(arrow, source, target)
    if reason is not None:
        return ArrowCheck("unchecked", reason)
    try:
        if _relation_holds(arrow, source, target, lsp):
            return ArrowCheck("confirmed")
        if _still_indexing(source, target, lsp):
            return ArrowCheck("unknown", "a language server is still indexing", partial=True)
        if source.partial or target.partial:
            return ArrowCheck("unknown", "a box's definitions could not all be looked up", partial=True)
        if arrow.kind != "extends" and target.kind != "file" and _names(source, target, lsp):
            return ArrowCheck("unknown", f"the code names {target.name}, but the language server cannot tell which one", named=True)
        return ArrowCheck("unconfirmed")
    except FAILURES as e:
        return ArrowCheck("unknown", _failure_reason(e))
