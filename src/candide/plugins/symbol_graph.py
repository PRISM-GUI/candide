"""The graph.* commands: callers, callees, supertypes, subtypes, members and the symbols a diff
touches, as plain data. Candide's MCP server lists every command, so agents get them as tools."""

from __future__ import annotations

import concurrent.futures
import contextlib
import pathlib
import time
from collections.abc import Callable

from candide.core.changed_symbols import deleted_definitions, symbols_touched
from candide.core.code_model import Unavailable
from candide.core.core import Core
from candide.core.location import Location, Position, Range
from candide.core.symbol_graph import RELATIONS, Answer, SymbolGraph, answer_to_dict
from candide.plugins.git import Git, inside_repository
from candide.core.trust import Trust

WAIT_SECONDS = 20.0
_POSITION_NOTE = "line and character are 0-based, as in the language server protocol."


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


def _timer(seconds: float) -> Callable[[], float]:
    end = time.monotonic() + seconds
    return lambda: max(0.0, end - time.monotonic())


class SymbolGraphPlugin:
    def __init__(self, core: Core, git: Git | None):
        self._core = core
        self._git = git
        self._root = core.workspace.root
        self._ours: dict[str, int] = {}  # documents this plugin opened, with their users
        self.graph = SymbolGraph(
            core.code_model,
            self._root,
            lambda: build_dirs(core),
            lambda path: file_stamp(core, path),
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
            f"The {relation} of the symbol at a position, as plain data: status "
            '("ok" or "unavailable" with a reason), partial (the server is still indexing), '
            f"total, and up to `limit` items. {_POSITION_NOTE} A position on a use of a symbol "
            "resolves to its definition first."
        )
        return command

    def changed_symbols(self, ref: str = "", limit: int = 50) -> dict:
        """The functions and classes a git diff touches, each with its callers (up to `limit`).
        `ref` "" is the work tree against HEAD, otherwise that commit; a deleted definition has
        "deleted": true and no callers."""
        left = _timer(WAIT_SECONDS)
        try:
            if self._git is None:
                raise Unavailable("no git repository")
            return self._changed(ref, limit, left)
        except (Unavailable, ValueError, OSError, TimeoutError, concurrent.futures.TimeoutError) as error:
            return {**_failed(str(error) or type(error).__name__, limit), "total": 0}

    def _related(self, relation: str, path: str, line: int, character: int, limit: int) -> dict:
        left = _timer(WAIT_SECONDS)
        key = self._key(path)
        try:
            with contextlib.ExitStack() as stack:
                self._use(stack, key, left)
                centre = self._centre(key, line, character, left)
                self._use(stack, centre.path, left)
                answer = self.graph.related_async(centre, relation).result(left())
                partial = self._indexing(centre.path)
        except (Unavailable, ValueError, OSError, TimeoutError, concurrent.futures.TimeoutError) as error:
            return _failed(str(error) or type(error).__name__, limit, relation)
        found = answer_to_dict(answer, limit, relation=relation)
        return {**found, "partial": found["partial"] or partial}

    def _centre(self, key: str, line: int, character: int, left) -> Location:
        at = Position(line, character)
        found = self._core.code_model.definition_async(Location(key, Range(at, at))).result(left())
        if not found:
            raise Unavailable(f"no symbol at {key}:{line}:{character}")
        return found[0]

    def _changed(self, ref: str, limit: int, left) -> dict:
        hunks = [h for h in self._git.changed_ranges(ref) if self._provider(h.path) is not None]
        base = f"{ref}^" if ref else "HEAD"
        symbols_of = _once(lambda path: self._symbols_of(path, left))
        changes = symbols_touched(
            hunks,
            symbols_of,
            lambda hunk: deleted_definitions(self._git.text_at(base, hunk.path), hunk),
        )
        items = [self._changed_item(change, limit, left) for change in changes]
        partial = any(self._indexing(change.path) for change in changes)
        return {
            "status": "ok",
            "reason": "",
            "partial": partial,
            "total": len(items),
            "items": items[:limit],
        }

    def _symbols_of(self, path: str, left) -> list:
        if not (self._root / path).is_file():
            return []
        with contextlib.ExitStack() as stack:
            self._use(stack, path, left)
            return self._core.code_model.document_symbols_async(path).result(left())

    def _changed_item(self, change, limit: int, left) -> dict:
        symbol = change.symbol
        item = {
            "name": change.name,
            "kind": symbol.kind if symbol else "",
            "path": change.path,
            "line": symbol.location.range.start.line if symbol else None,
            "character": symbol.location.range.start.character if symbol else None,
            "in_project": self.graph.in_project(change.path),
            "relation": "changed",
            "deleted": change.deleted,
        }
        if symbol is None:
            return {**item, "callers": _failed("the definition was deleted", limit, "callers")}
        return {**item, "callers": self._related_to(symbol.location, limit, left)}

    def _related_to(self, centre: Location, limit: int, left) -> dict:
        try:
            with contextlib.ExitStack() as stack:
                self._use(stack, centre.path, left)
                answer = self.graph.related_async(centre, "callers").result(left())
        except (Unavailable, ValueError, OSError, TimeoutError, concurrent.futures.TimeoutError) as error:
            return _failed(str(error) or type(error).__name__, limit, "callers")
        return answer_to_dict(answer, limit, relation="callers")

    def _key(self, path: str) -> str:
        candidate = pathlib.Path(path)
        if candidate.is_absolute() and candidate.resolve().is_relative_to(self._root):
            return candidate.resolve().relative_to(self._root).as_posix()
        return path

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
        self._on_ui(lambda: self._acquire(path), left())
        stack.callback(self._core.post, lambda: self._release(path))
        wait = getattr(provider, "wait_ready", None)
        if wait is not None and not wait(left()):
            raise Unavailable(f"the language server did not start in {WAIT_SECONDS:g} s")

    def _acquire(self, path: str) -> None:
        if path in self._ours:
            self._ours[path] += 1
        elif self._core.documents.get(path) is None:
            self._core.documents.open(path)
            self._ours[path] = 1

    def _release(self, path: str) -> None:
        # simplify: a file the user opens while a command holds it is closed under them with it
        if path not in self._ours:
            return
        self._ours[path] -= 1
        if self._ours[path] == 0:
            del self._ours[path]
            self._core.documents.close(path)

    def _on_ui(self, call: Callable[[], None], timeout: float) -> None:
        """Documents change on the UI thread only; a command runs on the MCP server's thread."""
        finished: concurrent.futures.Future = concurrent.futures.Future()

        def run() -> None:
            try:
                finished.set_result(call())
            except Exception as error:
                finished.set_exception(error)

        self._core.post(run)
        finished.result(timeout)


def _once(function: Callable[[str], list]) -> Callable[[str], list]:
    seen: dict[str, list] = {}
    return lambda path: seen[path] if path in seen else seen.setdefault(path, function(path))


def activate(core: Core):
    root = core.workspace.root
    git = Git(root) if inside_repository(root) and Trust().trusts(root) else None
    git = git if git is not None and git.available() else None
    return SymbolGraphPlugin(core, git).stop
