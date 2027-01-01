"""The graph.* commands: callers, callees, supertypes, subtypes, members and the symbols a diff
touches, as plain data. Candide's MCP server lists every command, so agents get them as tools."""

from __future__ import annotations

import concurrent.futures
import contextlib
import pathlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.changed_symbols import deleted_definitions, symbols_touched
from candide.core.code_model import Unavailable
from candide.core.core import Core
from candide.core.location import Location, Position, Range, text_slice
from candide.core.symbol_graph import (
    RELATIONS,
    Answer,
    SymbolGraph,
    SymbolNode,
    answer_to_dict,
    definition_at,
)
from candide.plugins.code_tools import CodeTools
from candide.plugins.function_sizes import FunctionSizes
from candide.plugins.git import Git, inside_repository
from candide.plugins.problem_list import ProblemList
from candide.core.trust import Trust

WAIT_SECONDS = 20.0
MAX_LIMIT = 1000
CALLERS_PER_CHANGE = 50
_POSITION_NOTE = "line and character are 0-based, as in the language server protocol."


@dataclass(frozen=True)
class ChangedEntry:
    name: str
    node: SymbolNode | None  # None: the diff deleted the definition
    path: str
    callers: Answer
    in_project: bool = True


@dataclass(frozen=True)
class Changes:
    status: str
    reason: str = ""
    partial: bool = False
    total: int = 0
    entries: tuple[ChangedEntry, ...] = ()


def build_dirs(core: Core) -> list[pathlib.Path]:
    active = core.workspace.active_build
    nearby = sorted(p for p in core.workspace.root.glob("builddir*") if p.is_dir())
    return [*([active.path] if active else []), *nearby]


def file_stamp(core: Core, path: str) -> object:
    """The open document's version, else the file's (mtime, size); a missing file never matches."""
    document = core.documents.get(path)
    if document is not None:
        return ("document", document.version)
    try:
        stat = (core.workspace.root / path).stat()
    except OSError:
        return object()
    return (stat.st_mtime_ns, stat.st_size)


def _failed(reason: str, limit: int, relation: str = "") -> dict:
    return answer_to_dict(Answer("unavailable", reason), limit, relation)


def _reason(error: Exception) -> str:
    if isinstance(error, (TimeoutError, concurrent.futures.TimeoutError)):
        return f"the language server did not answer in {WAIT_SECONDS:g} s"
    return str(error) or type(error).__name__


def _clamped(limit: int) -> int:
    return min(max(limit, 0), MAX_LIMIT)


def _timer(seconds: float) -> Callable[[], float]:
    end = time.monotonic() + seconds
    return lambda: max(0.0, end - time.monotonic())


class SymbolGraphPlugin:
    def __init__(self, core: Core, git: Git | None):
        self._core = core
        self._git = git
        self._root = core.workspace.root.resolve()
        self._holds: dict[str, int] = {}  # documents a command uses, with the number of users
        self._holds_lock = threading.Lock()
        self.graph = SymbolGraph(
            core.code_model,
            self._root,
            lambda: build_dirs(core),
            lambda path: file_stamp(core, path),
            lambda loc: self._indexing(loc.path),
        )
        self._unsubscribers = [
            core.workspace.observe(self._files_changed),
            core.documents.observe(self._document_event),
        ]
        for relation in RELATIONS:
            core.commands.command(f"graph.{relation}")(self._relation_command(relation))
        core.commands.command("graph.changed_symbols")(self.changed_symbols)

    def stop(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()

    def _files_changed(self, paths: set[str]) -> None:
        for path in paths:
            self.graph.forget(path)

    def _document_event(self, event: str, document) -> None:
        if event == "change" and document is not None:
            self.graph.forget(document.path)

    def _relation_command(self, relation: str):
        def command(path: str, line: int, character: int, limit: int = 50) -> dict:
            return self._related(relation, path, line, character, limit)

        command.__doc__ = (
            f"The {relation} of the symbol at a position. Plain data: status "
            '("ok" or "unavailable" with a reason), partial (the server is still indexing), '
            f"total, and up to `limit` items (clamped to 0..{MAX_LIMIT}). {_POSITION_NOTE} A position on a use of a symbol "
            "resolves to its definition first."
        )
        return command

    def changed_symbols(self, ref: str = "", limit: int = 50) -> dict:
        """The functions and classes a git diff touches, each with its callers (up to `limit`).
        `ref` "" is the work tree against HEAD, otherwise that commit; a deleted definition has
        "deleted": true and no callers."""
        limit = _clamped(limit)
        return _changes_to_dict(self.changes(ref, limit), limit)

    def changes(self, ref: str = "", limit: int = MAX_LIMIT) -> Changes:
        """`changed_symbols` as typed data, with every caller of each symbol. Blocks."""
        left = _timer(WAIT_SECONDS)
        try:
            return self._changed(self._repository(), ref, _clamped(limit), left)
        except Exception as error:
            return Changes("unavailable", _reason(error))

    def _related(self, relation: str, path: str, line: int, character: int, limit: int) -> dict:
        left = _timer(WAIT_SECONDS)
        limit = _clamped(limit)
        try:
            key = self._key(path)
            with contextlib.ExitStack() as stack:
                self._use(stack, key, left)
                centre = self._centre(key, line, character, left)
                self._use(stack, centre.path, left)
                self._require_definition(centre, left)
                answer = self.graph.related_async(centre, relation).result(left())
        except Exception as error:
            return _failed(_reason(error), limit, relation)
        return answer_to_dict(answer, limit, relation=relation)

    def _centre(self, key: str, line: int, character: int, left) -> Location:
        if line < 0 or character < 0:
            raise Unavailable(f"no symbol at {key}:{line}:{character}")
        at = Position(line, character)
        found = self._core.code_model.definition_async(Location(key, Range(at, at))).result(left())
        if not found:
            raise Unavailable(f"no symbol at {key}:{line}:{character}")
        return found[0]

    def _require_definition(self, centre: Location, left) -> None:
        symbols = self._core.code_model.document_symbols_async(centre.path).result(left())
        if definition_at(symbols, centre) is None:
            raise Unavailable(f"not a function, method or class: {self._word_at(centre)}")

    def _word_at(self, at: Location) -> str:
        document = self._core.documents.get(at.path)
        lines = document.text.splitlines() if document else []
        line = lines[at.range.start.line] if at.range.start.line < len(lines) else ""
        return re.match(r"\w*", text_slice(line, at.range.start.character)).group() or at.path

    def repository(self) -> Git | None:
        """Git is only on in a trusted folder; trusting it after start-up counts from then on."""
        self._git = self._git or open_git(self._root)
        return self._git

    def _repository(self) -> Git:
        git = self.repository()
        if git is None:
            raise Unavailable("no git repository")
        return git

    def _changed(self, git: Git, ref: str, limit: int, left) -> Changes:
        hunks = [h for h in git.changed_ranges(ref) if self._provider(h.path) is not None]
        base = f"{ref}^" if ref else "HEAD"
        symbols_of = _once(lambda path: self._symbols_of(path, left))
        changes = symbols_touched(
            hunks,
            symbols_of,
            lambda hunk: deleted_definitions(git.text_at(base, hunk.path), hunk),
            stop=lambda: left() <= 0,
        )
        entries = tuple(self._changed_entry(change, left) for change in changes[:limit])
        partial = left() <= 0 or any(self._indexing(change.path) for change in changes)
        return Changes("ok", "", partial, len(changes), entries)

    def _symbols_of(self, path: str, left) -> list:
        if not (self._root / path).is_file():
            return []
        with contextlib.ExitStack() as stack:
            self._use(stack, path, left)
            return self._core.code_model.document_symbols_async(path).result(left())

    def _changed_entry(self, change, left) -> ChangedEntry:
        symbol = change.symbol
        inside = self.graph.in_project(change.path)
        if symbol is None:
            gone = Answer("unavailable", "the definition was deleted")
            return ChangedEntry(change.name, None, change.path, gone, inside)
        node = SymbolNode(change.name, symbol.kind, symbol.location, inside)
        return ChangedEntry(
            change.name, node, change.path, self._callers_of(symbol.location, left), inside
        )

    def _callers_of(self, centre: Location, left) -> Answer:
        try:
            with contextlib.ExitStack() as stack:
                self._use(stack, centre.path, left)
                return self.graph.related_async(centre, "callers").result(left())
        except Exception as error:
            return Answer("unavailable", _reason(error))

    def key(self, path: str) -> str:
        """`path` as the graph names it: relative to the project, else absolute."""
        return self._key(path)

    def indexing(self, path: str) -> bool:
        """The server of `path` still reads the project: an answer may miss places."""
        return self._indexing(self._key(path))

    def definition(self, path: str, line: int, character: int) -> Location | None:
        """Where the symbol at a position is defined, None when the server knows no symbol there.
        Blocks until the language server is up: call it from a worker thread."""
        left = _timer(WAIT_SECONDS)
        key = self._key(path)
        with contextlib.ExitStack() as stack:
            self._use(stack, key, left)
            at = Position(line, character)
            found = self._core.code_model.definition_async(Location(key, Range(at, at))).result(left())
        return found[0] if found else None

    def document_symbols(self, path: str) -> list:
        """The symbols of `path`, which it opens first: a language server says nothing about a file
        nobody opened. Blocks until the server answers: call it from a worker thread."""
        left = _timer(WAIT_SECONDS)
        key = self._key(path)
        with contextlib.ExitStack() as stack:
            self._use(stack, key, left)
            return self._core.code_model.document_symbols_async(key).result(left())

    @contextlib.contextmanager
    def opened(self, path: str, seconds: float):
        """Keeps `path` open as a document, with its language server ready, for the `with` block.
        Blocks up to `seconds` for that: call it from a worker thread."""
        left = _timer(seconds)
        with contextlib.ExitStack() as stack:
            self._use(stack, self._key(path), left)
            yield

    def hold(self, path: str) -> None:
        """UI thread: keeps `path` open as a document (so its language server runs) until `drop`."""
        self._acquire(path)

    def drop(self, path: str) -> None:
        self._release(path)

    def _key(self, path: str) -> str:
        resolved = (self._root / path).resolve()  # a NUL byte raises ValueError here
        if resolved.is_relative_to(self._root):
            return resolved.relative_to(self._root).as_posix()
        return resolved.as_posix()

    def _provider(self, path: str):
        language = self._core.languages.for_path(path)
        return self._core.code_model.provider_of(language.name) if language else None

    def _indexing(self, path: str) -> bool:
        return bool(getattr(self._provider(path), "indexing", False))

    def _use(self, stack: contextlib.ExitStack, path: str, left) -> None:
        """Opens `path` as a document (which starts its language server) and waits for the server;
        the document closes again when `stack` does."""
        provider = self._provider(path)
        if provider is None:
            raise Unavailable(f"no language server for {path}")
        stack.callback(self._core.post, lambda: self._release(path))
        self._on_ui(lambda: self._acquire(path), left())
        wait = getattr(provider, "wait_ready", None)
        if wait is not None and not wait(left()):
            raise Unavailable(getattr(provider, "refusal", "") or f"language server not ready: it did not start in {WAIT_SECONDS:g} s")

    def _acquire(self, path: str) -> None:
        with self._holds_lock:
            self._core.documents.open(path, lease=True)
            self._holds[path] = self._holds.get(path, 0) + 1

    def _release(self, path: str) -> None:
        with self._holds_lock:
            if path not in self._holds:
                return
            self._holds[path] -= 1
            if self._holds[path] > 0:
                return
            del self._holds[path]
            self._core.documents.release(path)

    def _on_ui(self, call: Callable[[], None], timeout: float) -> None:
        """Documents change on the UI thread only; a command runs on the MCP server's thread."""
        if self._core.on_ui_thread():
            call()  # posting from the thread that runs the posts would wait for itself
            return
        finished: concurrent.futures.Future = concurrent.futures.Future()

        def run() -> None:
            try:
                finished.set_result(call())
            except Exception as error:
                finished.set_exception(error)

        self._core.post(run)
        finished.result(timeout)


def _changes_to_dict(changes: Changes, limit: int) -> dict:
    if changes.status != "ok":
        return {**_failed(changes.reason, limit), "total": 0}
    callers = min(limit, CALLERS_PER_CHANGE)
    return {
        "status": "ok",
        "reason": "",
        "partial": changes.partial,
        "total": changes.total,
        "items": [_changed_item(entry, callers) for entry in changes.entries],
    }


def _changed_item(entry: ChangedEntry, callers: int) -> dict:
    node = entry.node
    start = node.location.range.start if node else None
    return {
        "name": entry.name,
        "kind": node.kind if node else "",
        "path": entry.path,
        "line": start.line if start else None,
        "character": start.character if start else None,
        "in_project": entry.in_project,
        "relation": "changed",
        "deleted": node is None,
        "callers": answer_to_dict(entry.callers, callers, relation="callers"),
    }


def _once(function: Callable[[str], list]) -> Callable[[str], list]:
    seen: dict[str, list] = {}
    return lambda path: seen[path] if path in seen else seen.setdefault(path, function(path))


def open_git(root: pathlib.Path) -> Git | None:
    git = Git(root) if inside_repository(root) and Trust().trusts(root) else None
    return git if git is not None and git.available() else None


def activate(core: Core):
    plugin = SymbolGraphPlugin(core, open_git(core.workspace.root))
    core.symbol_graph = plugin
    CodeTools(core, plugin)
    ProblemList(core, plugin)
    core.add_teardown(FunctionSizes(core, plugin, plugin.repository).stop)
    return plugin.stop
