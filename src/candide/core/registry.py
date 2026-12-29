"""Who has which folder open: one Candide per folder. A lock says it, which the system frees when the
process ends, however it ends; beside it, a small file says who, and how to reach a background one."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import pathlib
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from candide.core.files import read_json, when_not_read, write_atomic
from candide.core.trust import user_state

_LOGGER = logging.getLogger(__name__)
_MAX_BYTES = 16 * 1024
_PATIENCE = 0.5  # seconds: `entries` holds a lock for an instant, and a new holder writes its file just after


@dataclass(frozen=True)
class Entry:
    folder: pathlib.Path
    pid: int
    address: str = ""  # of a background Candide's door
    key: str = field(default="", repr=False)
    door: bool = False  # it has one, or will

    @property
    def background(self) -> bool:
        return bool(self.address)

    @property
    def starting(self) -> bool:
        """A background one that cannot be reached yet."""
        return self.door and not self.address


class Taken(RuntimeError):
    """Another Candide has the folder: `entry` says which, None when that cannot be read."""

    def __init__(self, folder: pathlib.Path, entry: Entry | None):
        super().__init__(f"{folder} is open in another Candide")
        self.entry = entry


class Claim:
    """The folder is this process's until `release`, or its end."""

    def __init__(self, folder: pathlib.Path, lock: int, file: pathlib.Path, background: bool = False):
        self._lock, self._file = lock, file
        self._entry = Entry(folder, os.getpid(), door=background)
        self._write()

    def announce(self, address: str, key: str) -> None:
        self._entry = dataclasses.replace(self._entry, address=address, key=key)
        self._write()

    def release(self) -> None:
        try:
            when_not_read(lambda: self._file.unlink(missing_ok=True))
        except OSError:  # whoever reads it next sees that nobody holds the lock
            _LOGGER.warning("cannot remove %s", self._file, exc_info=True)
        finally:
            os.close(self._lock)

    def _write(self) -> None:
        write_atomic(self._file, json.dumps(dataclasses.asdict(self._entry), default=str))


def claim(folder: pathlib.Path, background: bool = False) -> Claim:
    """Raises Taken when another Candide has it. `background`: it will `announce` its door."""
    folder = the_folder(folder)
    lock_file, file = _files(folder)
    lock = _open_lock(lock_file)
    give_up = time.monotonic() + _PATIENCE
    try:
        while not _lock(lock):
            if time.monotonic() > give_up:
                os.close(lock)
                raise Taken(folder, _read(file))
            time.sleep(0.02)
    except OSError:  # a disk without locks: opening the folder matters more than who else has it
        _LOGGER.warning("cannot lock %s", lock_file, exc_info=True)
    try:
        return Claim(folder, lock, file, background)
    except BaseException:
        os.close(lock)
        raise


def the_folder(folder: pathlib.Path) -> pathlib.Path:
    """`folder` under its one name: a Mac's disk finds `Prog` as `prog` too, and `resolve` keeps what was typed."""
    folder = pathlib.Path(folder).resolve()
    return as_on_disk(folder) if sys.platform == "darwin" else folder


def as_on_disk(folder: pathlib.Path, names: Callable[[pathlib.Path], Iterable[str]] = os.listdir) -> pathlib.Path:
    """An absolute folder that exists, each part written as the disk has it. A disk that tells two cases apart has the
    exact name, which stays."""
    found = pathlib.Path(folder.anchor)
    for part in folder.parts[1:]:
        found /= _name_on_disk(part, found, names)
    return found


def _name_on_disk(part: str, parent: pathlib.Path, names: Callable[[pathlib.Path], Iterable[str]]) -> str:
    try:
        there = set(names(parent))
    except OSError:  # a folder one may cross but not list
        return part
    return part if part in there else next((name for name in sorted(there) if _same_name(name) == _same_name(part)), part)


def _same_name(name: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def open_elsewhere(name: str) -> str:
    return f"{name} is open in another Candide window"


def entries() -> list[Entry]:
    """The folders open now; what a process that died left is removed."""
    found = [_alive(file) for file in sorted(_folder().glob("*.json"))]
    return [entry for entry in found if entry is not None]


def _alive(file: pathlib.Path) -> Entry | None:
    lock = _open_lock(file.with_suffix(".lock"))
    try:
        if not _lock(lock, shared=True):
            return _read(file)
        file.unlink(missing_ok=True)
        return None
    except OSError:  # cannot tell
        return None
    finally:
        os.close(lock)


def _read(file: pathlib.Path) -> Entry | None:
    stored = read_json(file, _MAX_BYTES)
    try:
        return Entry(
            pathlib.Path(stored["folder"]), int(stored["pid"]), str(stored["address"]), str(stored["key"]),
            bool(stored.get("door", False)),
        )
    except (TypeError, KeyError, ValueError):
        return None


def _folder() -> pathlib.Path:
    folder = user_state() / "projects"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        folder.chmod(0o700)
    return folder


def _files(folder: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """The lock file stays when all is over: removing it while another process opens it would give two locks."""
    return beside(folder, ".lock"), beside(folder, ".json")


def beside(folder: pathlib.Path, suffix: str) -> pathlib.Path:
    """A file about the project `folder`, in Candide's own state: only the user can look into the folder it is in."""
    name = hashlib.sha256(os.path.normcase(str(the_folder(folder))).encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return _folder() / f"{name}{suffix}"


def _open_lock(file: pathlib.Path) -> int:
    return os.open(file, os.O_RDWR | os.O_CREAT, 0o600)  # not inherited: an agent does not keep the folder


if os.name == "nt":
    import msvcrt

    def _lock(descriptor: int, shared: bool = False) -> bool:
        try:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
else:
    import fcntl

    def _lock(descriptor: int, shared: bool = False) -> bool:
        try:
            fcntl.flock(descriptor, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
