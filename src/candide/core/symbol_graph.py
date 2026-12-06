import concurrent.futures
import pathlib
from dataclasses import dataclass
from typing import Callable

from candide.core.code_model import Call, CodeModel, HierarchyItem, Symbol
from candide.core.location import Location, Range

RELATIONS = ("callers", "callees", "supertypes", "subtypes", "members")
_CALL_RELATIONS = ("callers", "callees")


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
    ):
        self._code = code
        self._root = root.resolve()
        self._build_dirs = build_dirs
        self._stamp = stamp
        self._cache: dict[tuple, tuple[Answer, dict[str, object]]] = {}

    def in_project(self, path: str) -> bool:
        resolved = pathlib.Path(path).resolve()
        excluded = [self._root / "subprojects", *self._build_dirs()]
        return resolved.is_relative_to(self._root) and not any(
            resolved.is_relative_to(d.resolve()) for d in excluded
        )

    def forget(self, path: str) -> None:
        self._cache = {
            key: entry
            for key, entry in self._cache.items()
            if key[0] != path and path not in entry[1]
        }

    def related_async(
        self, loc: Location, relation: str
    ) -> concurrent.futures.Future[Answer]:
        key = (loc.path, loc.range.start, relation)
        cached = self._cached(key)
        if cached is not None:
            return _resolved(cached)
        before = self._stamp(loc.path)
        result: concurrent.futures.Future = concurrent.futures.Future()
        self._request(loc, relation).add_done_callback(
            lambda done: result.set_result(self._finish(key, loc, relation, before, done))
        )
        return result

    def _cached(self, key: tuple) -> Answer | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        answer, stamps = entry
        fresh = all(self._stamp(path) == stamp for path, stamp in stamps.items())
        return answer if fresh else None

    def _request(self, loc: Location, relation: str) -> concurrent.futures.Future:
        if relation == "members":
            return self._code.document_symbols_async(loc.path)
        return getattr(self._code, _REQUEST[relation])(loc)

    def _finish(self, key, loc, relation, before, done) -> Answer:
        error = done.exception()
        if error is not None:
            return _failed(error)
        if self._stamp(loc.path) != before:
            return _unavailable("the file changed while the answer was computed")
        answer = self._answer(loc, relation, done.result())
        stamps = {p: self._stamp(p) for p in _paths(loc, answer)}
        self._cache[key] = (answer, stamps)
        return answer

    def _answer(self, loc: Location, relation: str, raw: list) -> Answer:
        if relation == "members":
            return Answer("ok", items=tuple(self._related(m) for m in _members(loc, raw)))
        pairs = [_as_pair(entry) for entry in raw]
        others = [p for p in pairs if not _is_self(loc, p[0].location)]
        recursive = relation in _CALL_RELATIONS and len(others) != len(pairs)
        shown = pairs if relation not in _CALL_RELATIONS else others
        return Answer("ok", items=tuple(self._related(*p) for p in shown), recursive=recursive)

    def _related(self, item: HierarchyItem | Symbol, sites: tuple = ()) -> Related:
        node = SymbolNode(
            item.name,
            item.kind,
            item.location,
            self.in_project(item.location.path),
            getattr(item, "detail", ""),
        )
        return Related(node, sites)


_REQUEST = {
    "callers": "incoming_calls_async",
    "callees": "outgoing_calls_async",
    "supertypes": "supertypes_async",
    "subtypes": "subtypes_async",
}


def _resolved(value) -> concurrent.futures.Future:
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(value)
    return future


def _as_pair(entry: Call | HierarchyItem) -> tuple[HierarchyItem, tuple]:
    if isinstance(entry, Call):
        return entry.item, entry.sites
    return entry, ()


def _paths(loc: Location, answer: Answer) -> set[str]:
    return {loc.path, *(r.node.location.path for r in answer.items)}


def _members(loc: Location, symbols: list[Symbol]) -> list[Symbol]:
    centre = next((s for s in symbols if _is_self(loc, s.location)), None)
    if centre is None:
        return []
    start = centre.location.range.start
    next_twin = min(
        (
            s.location.range.start.line
            for s in symbols
            if s.name == centre.name
            and s.kind == centre.kind
            and s.location.range.start.line > start.line
        ),
        default=None,
    )
    return [
        s
        for s in symbols
        if s.container == centre.name
        and s.location.range.start.line > start.line
        and (next_twin is None or s.location.range.start.line < next_twin)
    ]
