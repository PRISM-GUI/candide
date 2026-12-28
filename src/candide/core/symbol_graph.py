import concurrent.futures
import dataclasses
import pathlib
import threading
from dataclasses import dataclass
from typing import Callable

from candide.core.changed_symbols import DEFINITION_KINDS
from candide.core.code_model import Call, CodeModel, HierarchyItem, Symbol
from candide.core.location import Location, Range

RELATIONS = ("callers", "callees", "supertypes", "subtypes", "members")
_CALL_RELATIONS = ("callers", "callees")
_REQUEST = {
    "callers": lambda code, loc: code.incoming_calls_async(loc),
    "callees": lambda code, loc: code.outgoing_calls_async(loc),
    "supertypes": lambda code, loc: code.supertypes_async(loc),
    "subtypes": lambda code, loc: code.subtypes_async(loc),
    "members": lambda code, loc: code.document_symbols_async(loc.path),
}


@dataclass(frozen=True)
class SymbolNode:
    name: str
    kind: str
    location: Location
    in_project: bool
    detail: str = ""


@dataclass(frozen=True)
class Related:
    node: SymbolNode
    sites: tuple[Range, ...] = ()


@dataclass(frozen=True)
class Answer:
    status: str  # "ok" | "unavailable"
    reason: str = ""
    partial: bool = False
    items: tuple[Related, ...] = ()
    recursive: bool = False  # the centre calls itself (callers/callees only)


def definition_at(symbols: list[Symbol], target: Location) -> Symbol | None:
    """The function, method or type whose name sits at `target`."""
    start = target.range.start
    return next(
        (s for s in symbols if s.kind in DEFINITION_KINDS and s.location.range.start == start), None
    )


TYPE_KINDS = frozenset({"class", "interface", "struct", "enum"})


def _unavailable(reason: str) -> Answer:
    return Answer("unavailable", reason)


def _failed(error: BaseException) -> Answer:
    return _unavailable(str(error) or type(error).__name__)


def _is_self(loc: Location, other: Location) -> bool:
    return loc.path == other.path and loc.range.start == other.range.start


def answer_to_dict(answer: Answer, limit: int, relation: str = "") -> dict:
    def entry(related: Related) -> dict:
        node = related.node
        start = node.location.range.start
        out = {
            "name": node.name,
            "kind": node.kind,
            "path": node.location.path,
            "line": start.line,
            "character": start.character,
            "in_project": node.in_project,
            "relation": relation,
        }
        if related.sites:
            out["call_sites"] = [
                {"line": s.start.line, "character": s.start.character}
                for s in related.sites
            ]
        return out

    return {
        "status": answer.status,
        "reason": answer.reason,
        "partial": answer.partial,
        "recursive": answer.recursive,
        "total": len(answer.items),
        "items": [entry(r) for r in answer.items[:limit]],
    }


class SymbolGraph:
    def __init__(
        self,
        code: CodeModel,
        root: pathlib.Path,
        build_dirs: Callable[[], list[pathlib.Path]],
        stamp: Callable[[str], object],
        indexing: Callable[[Location], bool] = lambda loc: False,
    ):
        self._code = code
        self._root = root.resolve()
        self._build_dirs = build_dirs
        self._stamp = stamp
        self._indexing = indexing
        self._lock = threading.Lock()
        self._clock = 0
        self._changed_at: dict[str, int] = {}
        self._cache: dict[tuple, tuple[Answer, dict[str, object]]] = {}

    def in_project(self, path: str, excluded: list[pathlib.Path] | None = None) -> bool:
        """`excluded` (from `excluded_dirs`) saves asking for the build folders once per path."""
        resolved = (self._root / path).resolve()
        excluded = self.excluded_dirs() if excluded is None else excluded
        return resolved.is_relative_to(self._root) and not any(
            resolved.is_relative_to(d) for d in excluded
        )

    def excluded_dirs(self) -> list[pathlib.Path]:
        return [(self._root / "subprojects").resolve(), *(d.resolve() for d in self._build_dirs())]

    def forget(self, path: str) -> None:
        with self._lock:
            self._clock += 1
            self._changed_at[path] = self._clock
            # simplify: any edit may add a call anywhere, so every answer goes; upgrade to
            # per-file dependencies once answers come from an index that records them
            self._cache.clear()

    def related_async(
        self, loc: Location, relation: str
    ) -> concurrent.futures.Future[Answer]:
        if relation not in RELATIONS:
            raise ValueError(f"unknown relation {relation!r}")
        result: concurrent.futures.Future = concurrent.futures.Future()
        self._ask(loc, relation, result, retry=True)
        return result

    def _ask(self, loc, relation, result, retry: bool) -> None:
        try:
            self._ask_unchecked(loc, relation, result, retry)
        except Exception as error:
            _settle(result, _failed(error))

    def _ask_unchecked(self, loc, relation, result, retry: bool) -> None:
        key = (loc.path, loc.range.start, relation)
        cached = self._cached(key)
        if cached is not None:
            return _settle(result, cached)
        with self._lock:
            started = self._clock
        was_indexing = self._indexing(loc)
        request = _REQUEST[relation](self._code, loc)
        request.add_done_callback(
            lambda done: self._completed(
                key, loc, relation, (started, was_indexing), retry, result, done
            )
        )

    def _completed(self, key, loc, relation, begun, retry, result, done) -> None:
        started, was_indexing = begun
        try:
            raw = done.result()
            answer = self._answer(loc, relation, raw)
            partial = was_indexing or self._indexing(loc)
            answer = dataclasses.replace(answer, partial=partial)
            stamps = {p: self._stamp(p) for p in _paths(loc, answer)}
            outcome = self._store(key, loc, answer, stamps, started)
        except Exception as error:
            return _settle(result, _failed(error))
        if outcome is _CENTRE_CHANGED and retry:
            return self._ask(loc, relation, result, retry=False)
        if outcome is _CENTRE_CHANGED:
            return _settle(
                result, _unavailable("the file changed while the server was answering")
            )
        _settle(result, answer)

    def _store(self, key, loc, answer, stamps, started):
        with self._lock:
            changed = {p for p in stamps if self._changed_at.get(p, 0) > started}
            if loc.path in changed:
                return _CENTRE_CHANGED
            # a partial answer (the server was still indexing) is returned but never cached, nor
            # an empty one: a server still reading the project answers "none"
            if not changed and not answer.partial and answer.items:
                self._cache[key] = (answer, stamps)
            return None

    def _cached(self, key: tuple) -> Answer | None:
        with self._lock:
            entry = self._cache.get(key)
        if entry is None:
            return None
        answer, stamps = entry
        fresh = all(self._stamp(path) == stamp for path, stamp in stamps.items())
        return answer if fresh else None

    def _answer(self, loc: Location, relation: str, raw: list) -> Answer:
        if relation == "members":
            return Answer("ok", items=self._relateds([(m, ()) for m in _members(loc, raw)]))
        pairs = [_as_pair(entry) for entry in raw]
        others = [p for p in pairs if not _is_self(loc, p[0].location)]
        recursive = relation in _CALL_RELATIONS and len(others) != len(pairs)
        shown = others if relation in _CALL_RELATIONS else pairs
        return Answer("ok", items=self._relateds(shown), recursive=recursive)

    def _relateds(self, entries: list[tuple[HierarchyItem | Symbol, tuple]]) -> tuple[Related, ...]:
        excluded = self.excluded_dirs()
        return tuple(
            Related(
                SymbolNode(
                    item.name,
                    item.kind,
                    item.location,
                    self.in_project(item.location.path, excluded),
                    getattr(item, "detail", ""),
                ),
                sites,
            )
            for item, sites in entries
        )


_CENTRE_CHANGED = object()


def _settle(future: concurrent.futures.Future, answer: Answer) -> None:
    if not future.done():
        future.set_result(answer)


def _as_pair(entry: Call | HierarchyItem) -> tuple[HierarchyItem, tuple]:
    if isinstance(entry, Call):
        return entry.item, entry.sites
    return entry, ()


def _paths(loc: Location, answer: Answer) -> set[str]:
    return {loc.path, *(r.node.location.path for r in answer.items)}


def _members(loc: Location, symbols: list[Symbol]) -> list[Symbol]:
    """A type's members; a function's locals are not members."""
    centre = next((s for s in symbols if _is_self(loc, s.location)), None)
    if centre is None or centre.kind not in TYPE_KINDS:
        return []
    start = centre.location.range.start
    last = _last_member_line(centre, symbols)
    return [
        s
        for s in symbols
        if s.container == centre.name
        and s.location.range.start.line > start.line
        and (last is None or s.location.range.start.line <= last)
    ]


def _last_member_line(centre: Symbol, symbols: list[Symbol]) -> int | None:
    """The last line a member can start on: the end of the type, or the one before its next namesake when the
    server gave no extent."""
    if centre.extent is not None:
        return centre.extent.end.line
    twin = min(
        (
            s.location.range.start.line
            for s in symbols
            if s.name == centre.name
            and s.kind == centre.kind
            and s.location.range.start.line > centre.location.range.start.line
        ),
        default=None,
    )
    return None if twin is None else twin - 1
