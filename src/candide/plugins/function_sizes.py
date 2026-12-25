"""How long the project's functions are, from the language servers' symbols, kept with the other facts. Read a
round at a time, the largest files first: a server may take seconds for one file."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
import time

from candide.core.code_model import Unavailable
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.workspace import is_vendored

SOURCE = "function.sizes"
_FUNCTIONS = {"function", "method", "constructor", "operator"}
_ROUND_SECONDS = 10.0
_WAIT_SECONDS = 20.0
_AT_ONCE = 3  # files: clangd may take half a gigabyte for one
_LARGEST_FILE = 1_000_000  # bytes: more is made by a program
_LOGGER = logging.getLogger(__name__)


def size_facts(path: str, stamp: list[int], symbols: list) -> list[Fact]:
    """The file as read, then each function whose extent the server tells."""
    start = Range(Position(0, 0), Position(0, 0))
    return [
        Fact("sized", Location(path, start), SOURCE, None, data={"stamp": stamp}),
        *(
            Fact(
                "function", Location(path, symbol.extent), SOURCE, None, symbol.name,
                symbol.extent.end.line - symbol.extent.start.line + 1, {"container": symbol.container},
            )
            for symbol in symbols
            if symbol.kind in _FUNCTIONS and symbol.extent is not None
        ),
    ]


class FunctionSizes:
    """The reader `sizes` of the charts. `files` opens documents and waits for their language server; `git()` is
    the project's repository, None when there is none or it is not trusted."""

    def __init__(self, core, files, git):
        self._core, self._files, self._git = core, files, git
        self._reading = threading.Lock()
        self._stopped = self._all_read = False
        self._without_server: set[str] = set()  # languages, until every other file is read: one may be installed
        core.fact_readers["sizes"] = self.read
        core.commands.command("facts.longest_functions")(self.longest)

    def stop(self) -> None:
        self._stopped = True

    def read(self) -> bool:
        """Reads files new or changed since they were read, for some seconds; True when some are left."""
        with self._reading:
            if self._all_read:
                self._without_server.clear()
            self._all_read = False
            waiting, end = self._waiting(), time.monotonic() + _ROUND_SECONDS
            with concurrent.futures.ThreadPoolExecutor(_AT_ONCE, "sizes") as pool:
                self._all_read = all(list(pool.map(lambda each: self._read_before(end, *each), waiting)))
            return not self._all_read and not self._stopped

    def _read_before(self, end: float, path: str, stamp: list[int]) -> bool:
        if self._stopped or time.monotonic() > end:
            return False
        self._read_file(path, stamp)
        return True

    def longest(self, limit: int = 20, path: str = "") -> dict:
        """The project's longest functions, as the language servers see them. {files_left, functions [{path, line, name,
        lines, container}]}, in a file or folder when `path` is given. With `files_left`, ask again: it reads on."""
        self.read()
        rows = self._core.facts.query(
            "select * from function_sizes where $path = '' or path = $path or starts_with(path, $path || '/') limit $limit",
            {"path": path.rstrip("/"), "limit": max(limit, 1)},
        )
        return {"files_left": len(self._waiting()), "functions": rows}

    def _waiting(self) -> list[tuple[str, list[int]]]:
        """The files to read, the largest first; what is known of those that left the project is forgotten."""
        known = {fact.location.path: fact.data["stamp"] for fact in self._core.facts.all("sized")}
        there = self._stamps()
        self._core.facts.replace_files(SOURCE, {path: [] for path in known.keys() - there.keys()})
        waiting = [(path, stamp) for path, stamp in there.items() if known.get(path) != stamp]
        return sorted(waiting, key=lambda each: -each[1][1])

    def _stamps(self) -> dict[str, list[int]]:
        """Each source file of the project's own, with when it was written and its size."""
        ignored = self._ignored()
        stamps = {}
        for path in self._core.workspace.files():
            if self._language(path) is None or is_vendored(path) or _under(path, ignored):
                continue
            try:
                status = (self._core.workspace.root / path).stat()
            except OSError:
                continue
            if status.st_size <= _LARGEST_FILE:
                stamps[path] = [status.st_mtime_ns, status.st_size]
        return stamps

    def _ignored(self) -> set[str]:
        git = self._git()
        return {path.rstrip("/") for path in git.ignored()} if git is not None else set()

    def _language(self, path: str) -> str | None:
        language = self._core.languages.code_for_path(path)
        if language is None or language.name in self._without_server:
            return None
        return language.name if self._core.code_model.provider_of(language.name) else None

    def _read_file(self, path: str, stamp: list[int]) -> None:
        language = self._language(path)
        if language is None:
            return
        try:
            with self._files.opened(path, _WAIT_SECONDS):
                symbols = self._core.code_model.document_symbols_async(path).result(_WAIT_SECONDS)
        except Unavailable:
            self._without_server.add(language)
            return
        except Exception:  # not text, or a server that chokes on it: not asked again until the file changes
            _LOGGER.info("no symbols of %s", path, exc_info=True)
            symbols = []
        self._core.facts.replace(SOURCE, path, size_facts(path, stamp, symbols))


def _under(path: str, folders: set[str]) -> bool:
    parts = path.split("/")
    return any("/".join(parts[:depth]) in folders for depth in range(1, len(parts) + 1))
