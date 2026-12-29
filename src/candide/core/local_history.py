"""What the files of a project were before, kept on this computer beside Candide's other state and never in the
project: one small database for each project, which only its user can read."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import pathlib
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from typing import NamedTuple

from candide.core.files import set_aside
from candide.core.registry import beside

_LOGGER = logging.getLogger(__name__)
SUFFIX = ".history"
MOST_OF_A_FILE = 50  # versions
MOST_DAYS = 30
MOST_BYTES = 50_000_000  # of a project, compressed
_SETTLES = 2.0  # seconds: a save then its formatter, or a tool that empties a file then fills it, is one change
_DAY = 86_400.0

FOUND, SAVED, CHANGED, DELETED = "found", "saved", "changed", "deleted"

_TABLES = """
PRAGMA auto_vacuum = FULL;
PRAGMA synchronous = NORMAL;
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, time REAL NOT NULL,
    kind TEXT NOT NULL, by TEXT NOT NULL, digest TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS versions_of ON versions (path, id);
CREATE TABLE IF NOT EXISTS texts (digest TEXT PRIMARY KEY, data BLOB NOT NULL);
"""
_NEWEST = "id IN (SELECT MAX(id) FROM versions GROUP BY path)"
# Each version with the size of it and of all the newer ones.
_SIZES = "SELECT id, SUM(LENGTH(data)) OVER (ORDER BY id DESC) AS so_far FROM versions JOIN texts USING (digest)"


class Version(NamedTuple):
    id: int
    path: str
    time: float
    kind: str  # FOUND (as it was before Candide saw it change), SAVED (by the user), CHANGED on disk, or DELETED
    by: str  # who or what wrote it, "" when not known
    digest: str  # of its text; a deleted file's is the last one it had


class LocalHistory:
    """Any thread."""

    def __init__(self, file: pathlib.Path, now: Callable[[], float] = time.time):
        self._now, self._lock = now, threading.RLock()
        self._db, self._is_together = _opened(file), False

    @contextlib.contextmanager
    def together(self) -> Iterator[None]:
        """What changes inside is written to the disk once, at its end: a slow disk takes a tenth of a second each time."""
        with self._lock:
            if self._is_together:
                yield
                return
            self._is_together = True
            try:
                with self._db:
                    yield
            finally:
                self._is_together = False

    def add(self, path: str, data: bytes, kind: str, by: str = "") -> bool:
        """Whether it is new: a file written again as it was is no version."""
        digest = _digest(data)
        with self.together():
            last = self._last(path)
            if _has(last, digest):
                return False
            if self._settles(last, by):
                self._forget(last)
                last = self._last(path)
            if not _has(last, digest):
                self._db.execute("INSERT OR IGNORE INTO texts VALUES (?, ?)", (digest, zlib.compress(data)))
                self._insert(path, kind, by, digest, self._now())
        return True

    def deleted(self, path: str, by: str = "", at: float | None = None) -> bool:
        """False when nothing is known of the file. `at`: one time for files that went together."""
        with self.together():
            last = self._last(path)
            if last is None or last.kind == DELETED:
                return False
            if self._settles(last, by):
                self._forget(last)
            self._insert(path, DELETED, by, last.digest, self._now() if at is None else at)
        return True

    def moved(self, old: str, new: str) -> None:
        """The file or the folder `old` goes on as `new`."""
        inside = f"{old}/"
        with self.together():
            self._db.execute(
                "UPDATE versions SET path = ? || substr(path, ?) WHERE path = ? OR substr(path, 1, ?) = ?",
                (new, len(old) + 1, old, len(inside), inside),
            )

    def last(self, path: str) -> Version | None:
        with self._lock:
            return self._last(path)

    def versions(self, path: str, limit: int = MOST_OF_A_FILE) -> list[Version]:
        """Newest first."""
        return self._read("path = ?", (path, limit))

    def newest(self, limit: int = MOST_OF_A_FILE) -> list[Version]:
        """Of every file."""
        return self._read("1", (limit,))

    def gone(self, limit: int = 1000) -> list[Version]:
        """The files that are deleted, the last one first."""
        return self._read(f"kind = '{DELETED}' AND {_NEWEST}", (limit,))

    def there(self) -> list[str]:
        """The files that were not deleted, as far as is known."""
        return [version.path for version in self._read(f"kind != '{DELETED}' AND {_NEWEST}", (-1,))]

    def data(self, id: int) -> tuple[Version, bytes] | None:
        found = self._read("id = ?", (id, 1))
        if not found:
            return None
        with self._lock:
            row = self._db.execute("SELECT data FROM texts WHERE digest = ?", (found[0].digest,)).fetchone()
        return None if row is None else (found[0], zlib.decompress(row[0]))

    def prune(self) -> None:
        """What is too old goes, but for the last text of a file that is there; then the oldest, until the rest fits."""
        too_old = self._now() - MOST_DAYS * _DAY
        with self.together():
            self._db.execute(f"DELETE FROM versions WHERE time < ? AND (kind = '{DELETED}' OR NOT {_NEWEST})", (too_old,))
            self._drop_texts()
            if self._size() > MOST_BYTES:
                self._db.execute(f"DELETE FROM versions WHERE id IN (SELECT id FROM ({_SIZES}) WHERE so_far > ?)", (MOST_BYTES,))
                self._drop_texts()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _read(self, which: str, values: tuple) -> list[Version]:
        with self._lock:
            rows = self._db.execute(f"SELECT * FROM versions WHERE {which} ORDER BY id DESC LIMIT ?", values).fetchall()
        return [Version(*row) for row in rows]

    def _last(self, path: str) -> Version | None:
        row = self._db.execute("SELECT * FROM versions WHERE path = ? ORDER BY id DESC LIMIT 1", (path,)).fetchone()
        return None if row is None else Version(*row)

    def _settles(self, last: Version | None, by: str) -> bool:
        """Whether `last` was a step of what comes now: no text that somebody may want is lost with it."""
        if last is None or last.by != by or not 0 <= self._now() - last.time < _SETTLES:
            return False
        return last.kind in (SAVED, DELETED) or last.kind == CHANGED and last.digest == _EMPTY

    def _insert(self, path: str, kind: str, by: str, digest: str, at: float) -> None:
        self._db.execute("INSERT INTO versions (path, time, kind, by, digest) VALUES (?, ?, ?, ?, ?)", (path, at, kind, by, digest))
        self._db.execute(
            "DELETE FROM versions WHERE path = ? AND id NOT IN (SELECT id FROM versions WHERE path = ? ORDER BY id DESC LIMIT ?)",
            (path, path, MOST_OF_A_FILE),
        )

    def _forget(self, version: Version) -> None:
        self._db.execute("DELETE FROM versions WHERE id = ?", (version.id,))

    def _drop_texts(self) -> None:
        self._db.execute("DELETE FROM texts WHERE digest NOT IN (SELECT digest FROM versions)")

    def _size(self) -> int:
        return self._db.execute("SELECT COALESCE(SUM(LENGTH(data)), 0) FROM texts").fetchone()[0]


def history_of(folder: pathlib.Path) -> LocalHistory:
    """The project's own; those of projects not opened for as long as a version is kept go."""
    file = beside(folder, SUFFIX)
    for other in file.parent.glob(f"*{SUFFIX}*"):
        if other != file and _is_old(other):
            other.unlink(missing_ok=True)
    history = LocalHistory(file)
    os.utime(file)
    return history


def _is_old(file: pathlib.Path) -> bool:
    try:
        return time.time() - file.stat().st_mtime > MOST_DAYS * _DAY
    except OSError:
        return False


def _digest(data: bytes) -> str:
    """git may give a file's lines other ends than the disk has: that is no change."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


_EMPTY = _digest(b"")


def _has(version: Version | None, digest: str) -> bool:
    return version is not None and version.kind != DELETED and version.digest == digest


def _opened(file: pathlib.Path) -> sqlite3.Connection:
    try:
        return _connected(file)
    except sqlite3.DatabaseError:
        _LOGGER.warning("%s cannot be read: a new history begins", file, exc_info=True)
        set_aside(file)
        return _connected(file)


def _connected(file: pathlib.Path) -> sqlite3.Connection:
    os.close(os.open(file, os.O_RDWR | os.O_CREAT, 0o600))  # sqlite's own files beside it take its permissions
    db = sqlite3.connect(file, check_same_thread=False)
    try:
        db.executescript(_TABLES)
    except sqlite3.DatabaseError:
        db.close()
        raise
    return db
