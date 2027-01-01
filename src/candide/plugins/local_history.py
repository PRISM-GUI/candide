"""Fills the project's local history: each save by the user, and each change on the disk while Candide is open, with
who made it when that is known. One worker reads the files, runs git and writes."""

from __future__ import annotations

import concurrent.futures
import functools
import itertools
import logging
import os
import pathlib
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable

from candide.agents.events import ToolCall
from candide.core.files import is_own_file, read_regular
from candide.core.local_history import CHANGED, FOUND, SAVED, LocalHistory, Version, history_of
from candide.core.trust import Trust
from candide.core.workspace import names_a_project_file
from candide.plugins.git import Git, inside_repository

_LOGGER = logging.getLogger(__name__)
MOST_BYTES = 1_000_000  # of a file
_MOST_FIRST = 2_000  # files, and bytes, read as the project opens
_MOST_FIRST_BYTES = 20_000_000
# simplify: git is run once for each file it knows and the history does not; `git cat-file --batch` would read them all at once.
_AT_ONCE = 100  # files read, then written together
_MOST_AT_ONCE = 500  # files of one change: a checkout's, that git has anyway
_AGENT_SECONDS = 30.0  # from an agent's word that it writes a file to the change seen
_RENAME_SECONDS = 10.0
_CHECKOUT_SECONDS = 2.0  # from the files git writes to the branch it moves, at most
_MOVED_SECONDS = 5.0  # from the branch that moved to the last file seen
_WRITES = {"edit", "delete", "move"}
YOU, GIT = "you", "git"


class HistoryKeeper:
    """`git`: None for a project in no repository, whose files are all kept."""

    def __init__(self, core, history: LocalHistory, git: Git | None):
        self._root, self._workspace = core.workspace.root, core.workspace
        self._history, self._git = history, git
        self._writers = _Writers(core)
        self._listed: set[str] = set()
        self._head = ""
        self._left: dict[str, float] = {}  # names that files were renamed from, and when
        self._observers: list[Callable[[], None]] = []
        self._closing = threading.Event()
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-history")
        self._later(self._first_look)
        self._stop_watching = core.workspace.observe(lambda paths: self._later(self._changed, set(paths)))

    def saved(self, path: str) -> None:
        """The user wrote it."""
        self._later(self._saved, path)

    def moved(self, old: str, new: str) -> None:
        self._later(self._moved, old, new)

    def read(self, call: Callable[[LocalHistory], object]) -> concurrent.futures.Future:
        """`call(history)`, after what happened before is written."""
        return self._worker.submit(call, self._history)

    def keep(self, paths: Iterable[str]) -> concurrent.futures.Future:
        """The files and folders as they are now, before something takes lines from them. Answers with the files that
        cannot be kept: too large, not text, ignored by git."""
        return self._worker.submit(self._keep, list(paths))

    def keep_text(self, path: str, data: bytes, by: str) -> concurrent.futures.Future:
        """A text of `path` that is not the one on the disk. Answers whether it is kept."""
        return self._worker.submit(self._keep_text, path, data, by)

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Called on the worker when there is something new. The answer ends it."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def close(self) -> None:
        self._stop_watching()
        self._writers.close()
        self._closing.set()
        self._worker.shutdown(wait=True)
        self._history.close()

    def _keep(self, paths: list[str]) -> list[str]:
        files = [file for path in paths for file in self._files_of(path) if os.path.lexists(self._root / file)]
        taken = set(self._not_ignored(files))
        return [file for file in files if file not in taken or not self._holds(file)]

    def _files_of(self, path: str) -> list[str]:
        if not (self._root / path).is_dir() or self._git is None:
            return [path]
        return [file for file in self._git.untracked() if file.startswith(f"{path.rstrip('/')}/")]

    def _holds(self, path: str) -> bool:
        self._note_before(path, self._head)
        data = self._read(path)
        if data is not None and self._history.add(path, data, CHANGED):
            self._tell()
        return data is not None

    def _keep_text(self, path: str, data: bytes, by: str) -> bool:
        if not _is_kept(data) or not self._not_ignored([path]):
            return False
        self._history.add(path, data, CHANGED, by)
        now = self._read(path)
        if now is not None:  # the newest version stays the one on the disk
            self._history.add(path, now, CHANGED)
        self._tell()
        return True

    def _later(self, call, *args) -> None:
        try:
            self._worker.submit(self._told, call, *args)
        except RuntimeError:  # closed: the watcher may still speak
            pass

    def _told(self, call, *args) -> None:
        try:
            if call(*args):
                self._tell()
        except (OSError, sqlite3.Error):
            _LOGGER.exception("the local history misses something")

    def _tell(self) -> None:
        for callback in list(self._observers):
            callback()

    def _first_look(self) -> bool:
        """What git does not have, to know what it was before its first change; and what went while Candide was closed.
        Candide may close meanwhile: the next look goes on with it."""
        self._history.prune()
        self._listed = set(self._workspace.files())
        self._head = self._head_now()
        with self._history.together():
            for path in self._history.there():
                if path not in self._listed and not os.path.lexists(self._root / path):
                    self._history.deleted(path)
        left, paths = _MOST_FIRST_BYTES, self._not_in_git()[:_MOST_FIRST]
        for at in range(0, len(paths), _AT_ONCE):
            if self._closing.is_set():
                break
            left = self._found(paths[at : at + _AT_ONCE], left)
        return True

    def _found(self, paths: list[str], left: int) -> int:
        """How many of `left` bytes may still be read."""
        with self._history.together():
            for path in self._until_closed(paths):
                data = self._read(path)
                if data is not None and (left := left - len(data)) >= 0:
                    self._history.add(path, data, FOUND)
        return left

    def _until_closed(self, paths: Iterable[str]) -> Iterable[str]:
        """The next look finds the others."""
        return itertools.takewhile(lambda _path: not self._closing.is_set(), paths)

    def _not_in_git(self) -> list[str]:
        if self._git is None:
            return sorted(self._listed)
        changed = {change.path for change in self._git.status().files} if self._head else set()
        return sorted((changed | set(self._git.untracked())) & self._listed)

    def _saved(self, path: str) -> bool:
        if not self._not_ignored([path]):
            return False
        self._note_before(path, self._head)
        data = self._read(path)
        return data is not None and self._history.add(path, data, SAVED, YOU)

    def _changed(self, paths: set[str]) -> bool:
        now, before, head = set(self._workspace.files()), self._listed, self._head
        self._listed = now
        gone = {path for path in before - now if not self._was_renamed(path) and not os.path.lexists(self._root / path)}
        touched = self._not_ignored(sorted((paths & now) | (now - before) | gone)[:_MOST_AT_ONCE])
        self._follow_head(touched)
        by_git = self._as_in_git(touched) if self._head != head or self._moved_lately() else set()
        at = time.time()
        with self._history.together():
            new = [self._note(path, path in gone, head, GIT if path in by_git else self._writers.of(path), at) for path in self._until_closed(touched)]
        self._history.prune()
        return any(new)

    def _note(self, path: str, gone: bool, head: str, by: str, at: float) -> bool:
        self._note_before(path, head)
        if gone:
            return self._history.deleted(path, by, at)
        data = self._read(path)
        return data is not None and self._history.add(path, data, CHANGED, by)

    def _note_before(self, path: str, head: str) -> None:
        """The first change of a file that git has: its text of then is asked of git."""
        if head and self._history.last(path) is None:
            code, data, _ = self._git._run_bytes(["git", "show", "--end-of-options", f"{head}:./{path}"])
            if code == 0 and _is_kept(data):
                self._history.add(path, data, FOUND, GIT)

    def _moved(self, old: str, new: str) -> bool:
        self._left[old] = time.monotonic()
        self._history.moved(old, new)
        return True

    def _was_renamed(self, path: str) -> bool:
        """Its past went with it: nothing was deleted."""
        since = time.monotonic() - _RENAME_SECONDS
        self._left = {old: at for old, at in self._left.items() if at > since}
        return any(path == old or path.startswith(f"{old}/") for old in self._left)

    def _read(self, path: str) -> bytes | None:
        try:
            if not is_own_file(self._root, path):
                return None
            data = read_regular(self._root / path, MOST_BYTES, allow_symlink=False)
        except OSError:  # too large, or gone already
            return None
        return data if _is_kept(data) else None

    def _head_now(self) -> str:
        if self._git is None:
            return ""
        code, out, _ = self._git._run(["git", "rev-parse", "--verify", "-q", "HEAD"])
        return out.strip() if code == 0 else ""

    def _follow_head(self, touched: list[str]) -> None:
        """A checkout writes the files, then the index, and moves HEAD last: waited for when `touched` may be of one."""
        end = time.monotonic() + _CHECKOUT_SECONDS
        head = first = self._head_now()
        while head == first and time.monotonic() < end and self._may_be_checked_out(touched) and not self._closing.wait(0.1):
            head = self._head_now()
        self._head = head

    def _moved_lately(self) -> bool:
        """Git's own files tell: nothing was seen here of a commit, nor of a checkout back to where HEAD was."""
        if (folder := self._git_folder) is None:
            return False
        return 0 <= time.time() - max(_written_at(folder / "HEAD"), _written_at(folder / "logs/HEAD")) < _MOVED_SECONDS

    @functools.cached_property
    def _git_folder(self) -> pathlib.Path | None:
        if self._git is None:
            return None
        code, out, _ = self._git._run(["git", "rev-parse", "--absolute-git-dir"])
        return pathlib.Path(out.strip()) if code == 0 else None

    def _may_be_checked_out(self, paths: list[str]) -> bool:
        """Git writes its index now, or has some of them there as they are on the disk and not in its last commit."""
        if self._git_folder is None or not paths:
            return False
        if (self._git_folder / "index.lock").exists():
            return True
        staged = self._differ("--cached") & set(paths)
        return bool(staged) and not staged <= self._differ()

    def _differ(self, *what: str) -> set[str]:
        code, out, _ = self._git._run(["git", "diff", "--no-ext-diff", "--name-only", "-z", "--relative", *what, "--"])
        return set(out.split("\0")) - {""} if code == 0 else set()

    def _not_ignored(self, paths: Iterable[str]) -> list[str]:
        paths = [path for path in paths if names_a_project_file(path) and _is_a_text(path)]
        if self._git is None or not paths:
            return paths
        code, out, _ = self._git._run_bytes(["git", "check-ignore", "-z", "--stdin"], given="\0".join(paths).encode())
        if code not in (0, 1):  # 1: none of them. Else it cannot be known, so nothing is kept
            return []
        ignored = set(out.decode().split("\0"))
        return [path for path in paths if path not in ignored]

    def _as_in_git(self, paths: list[str]) -> set[str]:
        """Those the commit checked out has as they are now."""
        code, out, _ = self._git._run(["git", "diff", "--no-ext-diff", "--name-only", "-z", "--relative", "HEAD", "--"])
        return set(paths) - set(out.split("\0")) - set(self._git.untracked()) if code == 0 else set()


def _written_at(file: pathlib.Path) -> float:
    """0.0 when it cannot be told: git may replace it at this instant."""
    try:
        return file.stat().st_mtime
    except OSError:
        return 0.0


class _Writers:
    """Which agent works in the project's own folder, and on what."""

    def __init__(self, core):
        self._root, self._agents = core.workspace.root, core.agents
        self._said: dict[str, tuple[str, float]] = {}  # a file an agent said it writes: the agent, and when
        self._stop = self._agents.observe(self._heard) if self._agents is not None else lambda: None

    def close(self) -> None:
        self._stop()

    def of(self, path: str) -> str:
        """"" when nobody said anything."""
        said = self._said.get(path)
        if said is not None and time.monotonic() - said[1] < _AGENT_SECONDS:
            return said[0]
        return next((f"while {running.spec.title} worked" for running in self._here() if running.busy), "")

    def _here(self) -> list:
        if self._agents is None:
            return []
        return [each for each in self._agents.running() if each.place == "folder" and each.root in (None, self._root)]

    def _heard(self, session: int, event: object) -> None:  # any thread
        if not isinstance(event, ToolCall) or event.kind not in _WRITES:
            return
        title = next((running.spec.title for running in self._here() if running.id == session), None)
        if title is not None:
            now = time.monotonic()
            recent = {path: said for path, said in self._said.items() if now - said[1] < _AGENT_SECONDS}
            self._said = recent | {self._named(path): (title, now) for path in event.paths}

    def _named(self, path: str) -> str:
        """As the project names it, by its text alone: it is an agent's word."""
        given = pathlib.PurePath(path)
        return (given.relative_to(self._root) if given.is_relative_to(self._root) else given).as_posix()


def _is_kept(data: bytes) -> bool:
    if len(data) > MOST_BYTES or b"\0" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _is_a_text(path: str) -> bool:
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:  # a name that is not one, which no database takes
        return False
    return True


class HistoryCommands:
    """What agents and the console ask of it."""

    def __init__(self, core, keeper: HistoryKeeper):
        self._keeper = keeper
        core.commands.command("history.versions")(self.versions)
        core.commands.command("history.text")(self.text)

    def versions(self, path: str = "", limit: int = 50) -> list[dict]:
        """What a file was before, newest first, committed or not; of every file with an empty `path`. Candide keeps a
        version at each save and each change on the disk, for 30 days: [{id, path, time (seconds since 1970), kind (found:
        as it was before its first change, saved: by the user, changed: on the disk, deleted), by}]."""
        limit = min(max(limit, 1), 500)
        read = functools.partial(_versions, path=path, limit=limit)
        return [{name: value for name, value in version._asdict().items() if name != "digest"} for version in self._keeper.read(read).result()]

    def text(self, version: int) -> str:
        """A file's text in the version `version` (an id of history.versions)."""
        found = self._keeper.read(lambda history: history.data(version)).result()
        if found is None:
            raise ValueError(f"no version {version}: history.versions lists them")
        return found[1].decode("utf-8")


def _versions(history: LocalHistory, path: str, limit: int) -> list[Version]:
    return history.versions(path, limit) if path else history.newest(limit)


def keep_history(core) -> HistoryKeeper | None:
    """None when what git ignores cannot be known: in a repository the user does not trust, or without git."""
    root = core.workspace.root
    git = Git(root) if inside_repository(root) else None
    if git is not None and not (Trust().trusts(root) and git.available()):
        return None
    try:
        history = history_of(root)
    except (OSError, sqlite3.Error):
        _LOGGER.exception("no local history")
        return None
    keeper = HistoryKeeper(core, history, git)
    core.add_teardown(keeper.close)
    HistoryCommands(core, keeper)
    return keeper
