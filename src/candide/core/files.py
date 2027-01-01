"""Writing a file so that a reader sees the old one or the new one, and nothing else."""

import errno
import json
import logging
import os
import pathlib
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Callable

from candide.core.line_match import steps

_LOGGER = logging.getLogger(__name__)
_READ_SECONDS = 0.5 if os.name == "nt" else 0.0
_MOST_BYTES = 5_000_000  # of a source
_ENDINGS = re.compile(r"(\r\n|\r|\n)")
_ESCAPED = re.compile(rb"\\([0-7]{3}|.)")
_ESCAPED_LETTERS = {b"t": b"\t", b"n": b"\n", b"r": b"\r"}


def write_atomic(path: pathlib.Path, text: str) -> None:
    """Writes through a fresh temporary file in the same folder (`mkstemp` makes it with
    O_EXCL, so a link planted at a guessable name is never followed), then renames it over `path`."""
    _write_then_rename(path, lambda descriptor: _fill(descriptor, "w", text, None))


def save_text(path: pathlib.Path, text: str) -> None:
    """Writes a source file with the line endings it has on disk, each line its own (a new one gets
    "\\n"). Text is read with every ending turned into "\\n", so writing it back as is would change
    each line."""
    try:
        old = path.read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        old = ""
    path.write_bytes(with_endings(old, text.replace("\r\n", "\n")).encode("utf-8"))


def with_endings(old: str, text: str) -> str:
    """`text`, whose lines end in "\\n", with the endings of `old`: a line `old` has too keeps its
    own (a changed one that of the line it replaces), a new one gets the first line's."""
    pieces = _ENDINGS.split(old)
    old_lines, endings = pieces[::2], [*pieces[1::2], ""]
    kinds = set(endings[:-1])
    if len(kinds) <= 1:
        return text.replace("\n", next(iter(kinds), "\n"))
    lines, kept = text.split("\n"), []
    for _kind, first, last, start, end in steps(old_lines, lines):
        own = endings[first:last][: end - start]
        kept += own + [endings[0]] * (end - start - len(own))
    # The last line ends nothing; one that was last and no longer is has no ending of its own.
    return "".join(line + (ending or endings[0]) for line, ending in zip(lines, kept[:-1])) + lines[-1]


def as_document(text: str) -> str:
    """`text` as a document holds it, its lines ended by "\\n": a program writes "\\r\\n" on Windows."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def written_whole(path: str) -> bool:
    """Whether a path is written from its root: `/usr/include/x.h`, which `PurePath.is_absolute` says no to on Windows,
    where only a drive makes one absolute."""
    return bool(pathlib.PurePath(path).root)


def resolve(file: str, folder: pathlib.Path) -> pathlib.PurePath:
    """The file that a program running in `folder` named, as an absolute normalised path."""
    # normpath, not resolve: no disk access, so a remote runner's paths work the same. A whole path is not joined: on
    # Windows `/usr/include/x.h` would take the folder's drive.
    return pathlib.PurePath(os.path.normpath(file if written_whole(file) else folder / file))


def write_bytes_atomic(path: pathlib.Path, data: bytes, permissions: int) -> None:
    """The same for bytes, kept exactly, with `permissions` (mkstemp's file is 0600)."""
    _write_then_rename(path, lambda descriptor: _fill(descriptor, "wb", data, permissions))


def _write_then_rename(path: pathlib.Path, fill) -> None:
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        fill(descriptor)
        when_not_read(lambda: os.replace(temporary, path))
    except BaseException:
        pathlib.Path(temporary).unlink(missing_ok=True)
        raise


def when_not_read(change: Callable[[], None]) -> None:
    """Windows refuses to replace or remove a file while another process reads it, for an instant here."""
    give_up = time.monotonic() + _READ_SECONDS
    while True:
        try:
            return change()
        except PermissionError:
            if time.monotonic() >= give_up:
                raise
        time.sleep(0.01)


def replace_folder(folder: pathlib.Path, new: pathlib.Path) -> None:
    """The old folder goes only once the new one is in its place: a file of it that is in use keeps it from moving on Windows."""
    old = new.with_name(f"{new.name}.old")
    if not folder.exists():
        when_not_read(lambda: os.replace(new, folder))
        return
    when_not_read(lambda: os.replace(folder, old))
    try:
        when_not_read(lambda: os.replace(new, folder))
    except OSError:
        when_not_read(lambda: os.replace(old, folder))
        raise
    shutil.rmtree(old, ignore_errors=True)


def _fill(descriptor: int, mode: str, content, permissions: int | None) -> None:
    encoding = "utf-8" if "b" not in mode else None
    with os.fdopen(descriptor, mode, encoding=encoding) as file:
        file.write(content)
        # fchmod changes the file written, never what a name points to; Windows has no
        # exec bit, and only gained fchmod in 3.13.
        if permissions is not None and hasattr(os, "fchmod"):
            os.fchmod(file.fileno(), permissions)


def write_json(path: pathlib.Path, value, *, ensure_ascii: bool = True) -> None:
    """`value` written as a file of Candide keeps it, whole or not at all."""
    write_atomic(path, json.dumps(value, indent=1, ensure_ascii=ensure_ascii))


def read_json(path: pathlib.Path, max_bytes: int, allow_symlink: bool = True) -> object | None:
    """What a JSON file that a cloned project controls holds, or None: nothing when it is
    missing; one warning when it is not a regular file (a FIFO would block a read), a forbidden
    symlink, too big, unreadable, not JSON, or so deeply nested that parsing it overflows the stack."""
    try:
        return json.loads(read_regular(path, max_bytes, allow_symlink))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        _LOGGER.warning("ignoring %s: %s", path, error)
        return None


def folder_in(kept: pathlib.Path | None, name: str) -> pathlib.Path | None:
    """The folder `name` of what Candide keeps in the project, made when it is not there; None without one, or when the
    project brought a link in its place."""
    if kept is None:
        return None
    folder = kept / name
    try:
        folder.mkdir(exist_ok=True)
        return folder if folder.resolve() == kept.resolve() / name else None
    except OSError:
        return None


def is_own_file(root: pathlib.Path, path: str) -> bool:
    """Whether `path` is in the folder `root` (itself resolved) and reached through no link: a cloned
    project's link could lead to any file."""
    file = root / path
    return file.is_relative_to(root) and file.resolve() == file


def project_text(root: pathlib.Path, texts: dict[str, str], path: str) -> str | None:
    """The text of a source of the project, its lines ended by "\\n": from `texts`, those of the open files, else from
    the disk. None when it has none to read."""
    if path in texts:
        return texts[path]
    if not is_own_file(root, path):
        return None
    try:
        text = read_regular(root / path, _MOST_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return as_document(text)


def read_own_text(root: pathlib.Path, path: str, max_bytes: int) -> str | None:
    """The text of a file of the project, or None: one reached through a link may lead out of it, and one that cannot be
    read is not known."""
    if not is_own_file(root, path):
        return None
    try:
        return read_regular(root / path, max_bytes, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return None


def set_aside(path: pathlib.Path) -> None:
    """Before writing over a file that could not be read: what is in it may still matter to the user."""
    if path.exists():
        path.replace(path.with_name(f"{path.name}.{time.time_ns()}"))


def read_regular(path: pathlib.Path, max_bytes: int, allow_symlink: bool) -> bytes:
    """Opening without blocking and checking what was opened leaves no swap to race: a FIFO
    swapped in after a check would still block a plain open."""
    no_follow = 0 if allow_symlink else getattr(os, "O_NOFOLLOW", 0)
    if not allow_symlink and not no_follow:
        _refuse_link(path)
    # Windows has no O_NONBLOCK (nor FIFOs to block on) and opens in text mode without O_BINARY.
    extra = getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, os.O_RDONLY | extra | no_follow)
    with os.fdopen(descriptor, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError("is not a regular file")
        data = file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise OSError(f"is too large (over {max_bytes} bytes)")
    return data


def unescaped(name: str) -> str:
    """A name as Git or a compiler writes it between quotes: its backslash escapes read, its bytes as UTF-8."""
    return _ESCAPED.sub(_one_escape, name.encode()).decode("utf-8", errors="replace")


def _one_escape(found: re.Match) -> bytes:
    if found[1] in _ESCAPED_LETTERS:
        return _ESCAPED_LETTERS[found[1]]
    return bytes([int(found[1], 8) & 255]) if len(found[1]) == 3 else found[1]


def _refuse_link(path: pathlib.Path) -> None:
    """Where open cannot refuse a link itself (Windows): a check before opening.
    simplify: a link swapped in between the check and the open is followed; Windows'
    FILE_FLAG_OPEN_REPARSE_POINT through CreateFile would close that."""
    status = os.lstat(path)
    attributes = getattr(status, "st_file_attributes", 0)
    reparse = attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if stat.S_ISLNK(status.st_mode) or reparse:
        raise OSError(errno.ELOOP, "is a symlink", str(path))
