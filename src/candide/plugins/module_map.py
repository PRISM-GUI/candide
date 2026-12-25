"""Scan the workspace's imports into facts, keep them current, and answer graph.modules."""

from __future__ import annotations

import functools
import itertools
import json
import logging
import pathlib
import queue
import shlex
import threading
from collections.abc import Callable, Sequence

from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.imports import (
    CPP_SUFFIXES,
    PYTHON_SUFFIXES,
    include_uses,
    python_name,
    python_roots,
    python_uses,
)
from candide.core.location import Location, Position, Range
from candide.core.module_map import FolderView, folder_view, normalize_folder

MAX_BYTES = 2 * 1024 * 1024
_AT_ONCE = 200  # files whose uses are stored in one step
_FIRST_SCAN_SECONDS = 20.0  # what a command waits for it; its answer says when it is partial
_STOP = object()


_log = logging.getLogger(__name__)


def _include_flags(tokens: list[str]) -> list[str]:
    """The -I/-isystem/-iquote dirs of a compile line, joined or separate."""
    names: list[str] = []
    for i, token in enumerate(tokens):
        for prefix in ("-I", "-isystem", "-iquote"):
            if token == prefix and i + 1 < len(tokens):
                names.append(tokens[i + 1])
            elif token.startswith(prefix) and len(token) > len(prefix):
                names.append(token[len(prefix) :])
    return names


def _is_text(path: str) -> bool:
    """A file's name may be any bytes on Linux: the database takes text only."""
    try:
        path.encode()
    except UnicodeEncodeError:
        return False
    return True


def _dirs_of(include_dirs: tuple[dict[str, list[str]], list[str]], path: str) -> list[str]:
    per_entry, union = include_dirs
    return per_entry.get(path, union)


def _keys(facts: list[Fact]) -> list[tuple[int, str]]:
    return sorted((fact.location.range.start.line, fact.data["target"]) for fact in facts if fact.source == "imports")


class ModuleMapPlugin:
    """What uses what, from the imports. Every file is read at the first question, or at once with `at_once`."""

    def __init__(self, core: Core, at_once: bool = True):
        self._core = core
        self._root = core.workspace.root
        self._scanned = threading.Event()  # all the files, once
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._include_dirs_cache: tuple[dict[str, list[str]], list[str]] | None = None
        self._scannable_set: frozenset[str] | None = None
        self._known: frozenset[str] = frozenset()
        self._unresolved: dict[str, frozenset[str]] = {}
        self._observers: list[Callable[[], None]] = []
        self._unsubscribers = [
            core.workspace.observe(self._changed),
            core.workspace.observe_build(self._build_changed),
        ]
        core.commands.command("graph.modules")(self.modules)
        self._jobs: queue.Queue = queue.Queue()
        self._starting = threading.Lock()
        self._thread: threading.Thread | None = None
        if at_once:
            self._start()

    def _start(self) -> None:
        with self._starting:
            if self._thread is None and not self._stopping.is_set():
                self._jobs.put(self._scan)  # the worker's first job
                self._thread = threading.Thread(target=self._run_jobs, name="candide-modules", daemon=True)
                self._thread.start()

    @property
    def partial(self) -> bool:
        self._start()
        return not self._scanned.is_set()

    def stop(self) -> None:
        with self._starting:
            self._stopping.set()
        if self._thread is not None:
            self._jobs.put(_STOP)  # the sentinel is drained after the current job
            self._thread.join()
        for unsubscribe in self._unsubscribers:
            unsubscribe()

    def _run_jobs(self) -> None:
        while True:
            job = self._jobs.get()
            if job is _STOP:
                return
            if self._stopping.is_set():
                continue
            try:
                job()
            except Exception:
                _log.exception("a module map job failed")

    def _put(self, job) -> None:
        if self._thread is not None and not self._stopping.is_set():  # not started: the scan will see it
            self._jobs.put(job)

    def uses(self) -> list[tuple[str, str]]:
        self._start()
        return [
            (row["path"], json.loads(row["data"])["target"])
            for row in self._core.facts.query(
                "select path, data from facts where kind = 'uses' and source = 'imports'"
            )
        ]

    def view(self, folder: str) -> FolderView:
        return folder_view(self.uses(), self._scannable(), folder)

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        self._observers.append(callback)
        self._start()

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def modules(self, folder: str = "") -> dict:
        """One folder's view of what uses what: nodes (path, kind, files) and weighted links."""
        folder = normalize_folder(folder)
        if self.partial and not self._stopping.is_set():
            self._scanned.wait(_FIRST_SCAN_SECONDS)
        view = self.view(folder)
        return {
            "folder": folder,
            "partial": self.partial,
            "nodes": [
                {"path": node.path, "kind": node.kind, "files": node.files}
                for node in view.nodes
            ],
            "links": [
                {"from": src, "to": dst, "weight": weight} for src, dst, weight in view.links
            ],
        }

    def _scan(self) -> None:
        # simplify: the first scan reads every file serially; ceiling: very large workspaces;
        # upgrade path: a pool or an mtime cache.
        paths = self._scannable()
        self._known = frozenset(paths)
        self._scannable_set = frozenset(paths)
        try:
            self._scan_files(paths)
        finally:
            self._scannable_set = None
            self._scanned.set()
            self._notify()

    def _scannable(self) -> list[str]:
        wanted = PYTHON_SUFFIXES | CPP_SUFFIXES
        return [path for path in self._core.workspace.files() if self._suffix(path) in wanted and _is_text(path)]

    def _scan_file(self, path: str) -> bool:
        return self._scan_files([path])

    def _scan_files(self, paths: Sequence[str]) -> bool:
        """True when some of the files' facts were replaced."""
        changed = False
        for at_once in itertools.batched(paths, _AT_ONCE):
            with self._lock:
                read = dict(filter(None, map(self._read, at_once)))
                if self._stopping.is_set():
                    return changed
                stored = self._core.facts.of_files(read, "uses")
                news = {path: facts for path, facts in read.items() if _keys(facts) != _keys(stored[path])}
                self._core.facts.replace_files("imports", news)  # nothing new tells no observer
                changed = changed or bool(news)
        return changed

    def _read(self, path: str) -> tuple[str, list[Fact]] | None:
        """The file and what it uses; None when it cannot be told."""
        if self._stopping.is_set() or not _is_text(path):
            return None
        full = self._root / path
        try:
            text = full.read_text(encoding="utf-8", errors="replace") if full.stat().st_size <= MAX_BYTES else ""
        except OSError:
            text = ""  # deleted in the meantime: its facts go away
        try:
            facts, self._unresolved[path] = self._facts_for(path, text)
        except Exception:
            _log.exception("scanning %s failed", path)
            return None
        return path, facts

    def _facts_for(self, path: str, text: str) -> tuple[list[Fact], frozenset[str]]:
        suffix = self._suffix(path)
        unresolved: set[str] = set()
        if suffix in PYTHON_SUFFIXES:
            uses = python_uses(path, text, self._python_roots(), self._exists, unresolved)
        elif suffix in CPP_SUFFIXES:
            uses = include_uses(path, text, self._include_dirs_for(path), self._exists, unresolved)
        else:
            uses = []
        facts = [
            Fact(
                "uses",
                Location(path, Range(Position(line, 0), Position(line, 0))),
                "imports",
                None,
                data={"target": target},
            )
            for line, target in uses
        ]
        return facts, frozenset(unresolved)

    def _changed(self, paths: set[str]) -> None:
        self._put(functools.partial(self._reconcile, frozenset(paths)))

    def _reconcile(self, paths: frozenset[str]) -> None:
        previous = self._known
        current = frozenset(self._scannable())
        new_code = current - previous
        self._known = current
        self._scannable_set = current
        try:
            dropped = self._drop_gone(previous, current)  # runs even when the set said "unchanged"
            # the map is drawn from the file set and the facts: a change to either is news
            changed = current != previous or dropped
            wanted = PYTHON_SUFFIXES | CPP_SUFFIXES
            for path in sorted(paths):
                full = self._root / path
                if full.is_dir() or self._suffix(path) not in wanted:
                    for candidate in sorted(current):
                        if candidate.startswith(path + "/"):
                            changed = self._scan_file(candidate) or changed
                else:
                    changed = self._scan_file(path) or changed
            if new_code:
                changed = self._rescan_unresolved(new_code) or changed
        finally:
            self._scannable_set = None
            if changed:  # an unchanged save must not redraw the map
                self._notify()

    def _drop_gone(self, previous: frozenset[str], current: frozenset[str]) -> bool:
        dropped = False
        for path in previous - current:
            self._unresolved.pop(path, None)
            if any(f.source == "imports" for f in self._core.facts.of(path, "uses")):
                self._core.facts.replace("imports", path, [])
                dropped = True
        return dropped

    def _rescan_unresolved(self, new_paths: frozenset[str]) -> bool:
        """Rescan the files whose recorded misses could name one of `new_paths`."""
        changed = False
        for path in sorted(self._unresolved):
            names = self._unresolved[path]
            if path not in self._known or not names:
                continue
            if any(self._could_name(path, name, new) for name in names for new in new_paths):
                changed = self._scan_file(path) or changed
        return changed

    def _could_name(self, path: str, name: str, new_path: str) -> bool:
        """Whether the file that once failed to find `name` might find it in `new_path`."""
        if self._suffix(path) in PYTHON_SUFFIXES:
            target = python_name(new_path)
            return target is not None and name.rsplit(".", 1)[-1] == target
        return name.rsplit("/", 1)[-1] == new_path.rsplit("/", 1)[-1]

    def _build_changed(self, build) -> None:
        self._put(self._rescan_cpp)  # the cache is the worker's: clearing it here would wait for a scan

    def _rescan_cpp(self) -> None:
        """The build changed: the files it gives other include folders than before are read again."""
        before, self._include_dirs_cache = self._include_dirs_cache, self._compute_include_dirs()
        known = self._scannable()
        previous, self._known = self._known, frozenset(known)
        self._drop_gone(previous, self._known)
        code = [path for path in known if self._suffix(path) in CPP_SUFFIXES]
        paths = [
            path for path in code
            if before is None or path not in previous or _dirs_of(before, path) != _dirs_of(self._include_dirs_cache, path)
        ]
        self._scannable_set = self._known
        try:
            self._scan_files(paths)
            if new := self._known - previous:  # the watcher's job, which comes next, will not see them as new
                self._rescan_unresolved(new)
        finally:
            self._scannable_set = None
            self._notify()

    def _notify(self) -> None:
        for callback in list(self._observers):
            callback()

    def _suffix(self, path: str) -> str:
        return pathlib.PurePosixPath(path).suffix.lower()

    def _exists(self, path: str) -> bool:
        if self._scannable_set is not None:  # built once per pass: no per-lookup stat
            return path in self._scannable_set
        return (self._root / path).is_file()

    def _python_roots(self) -> list[str]:
        return python_roots(lambda folder: (self._root / folder).is_dir())

    def _include_dirs_for(self, path: str) -> list[str]:
        """The -I dirs that resolve `path`'s includes: its own entry's, or the first-seen union."""
        if self._include_dirs_cache is None:
            self._include_dirs_cache = self._compute_include_dirs()
        return _dirs_of(self._include_dirs_cache, path)

    def _compute_include_dirs(self) -> tuple[dict[str, list[str]], list[str]]:
        build = self._core.workspace.active_build
        if build is None or build.compile_commands is None:
            return {}, []
        try:
            entries = json.loads(build.compile_commands.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, []
        per_entry: dict[str, list[str]] = {}
        union: list[str] = []
        for entry in entries:
            try:
                directory = pathlib.Path(entry.get("directory") or self._root)
                if "arguments" in entry:
                    tokens = list(entry["arguments"])
                else:
                    tokens = shlex.split(entry.get("command", ""))
            except (ValueError, TypeError):
                continue  # a broken entry: skip it, keep the rest
            dirs = self._entry_dirs(directory, tokens)
            for name in dirs:
                if name not in union:
                    union.append(name)
            file = entry.get("file")
            if file:
                key = self._entry_file(directory, file)
                if key is not None:
                    known = per_entry.setdefault(key, [])
                    for name in dirs:
                        if name not in known:
                            known.append(name)
        return per_entry, union

    def _entry_dirs(self, directory: pathlib.Path, tokens: list[str]) -> list[str]:
        dirs: list[str] = []
        for name in _include_flags(tokens):
            try:
                relative = (directory / name).resolve().relative_to(self._root)
            except (ValueError, OSError):
                continue  # outside the workspace
            if relative.as_posix() not in dirs:
                dirs.append(relative.as_posix())
        return dirs

    def _entry_file(self, directory: pathlib.Path, file: str) -> str | None:
        try:
            return (directory / file).resolve().relative_to(self._root).as_posix()
        except (ValueError, OSError):
            return None  # outside the workspace


def activate(core: Core):
    plugin = ModuleMapPlugin(core, at_once=core.host is None)
    core.module_map = plugin
    return plugin.stop
