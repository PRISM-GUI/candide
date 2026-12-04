"""Writing a file so that a reader sees the old one or the new one, and nothing else."""

import json
import logging
import os
import pathlib
import stat
import tempfile

_LOGGER = logging.getLogger(__name__)


def write_atomic(path: pathlib.Path, text: str) -> None:
    """Writes through a fresh temporary file in the same folder (`mkstemp` makes it with
    O_EXCL, so a link planted at a guessable name is never followed), then renames it over `path`."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        pathlib.Path(temporary).unlink(missing_ok=True)
        raise


def read_json(path: pathlib.Path, max_bytes: int, allow_symlink: bool = True) -> object | None:
    """What a JSON file that a cloned project controls holds, or None: nothing when it is
    missing; one warning when it is not a regular file (a FIFO would block a read), a forbidden
    symlink, too big, unreadable, not JSON, or so deeply nested that parsing it overflows the stack."""
    try:
        return json.loads(_read_regular(path, max_bytes, allow_symlink))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        _LOGGER.warning("ignoring %s: %s", path, error)
        return None


def _read_regular(path: pathlib.Path, max_bytes: int, allow_symlink: bool) -> bytes:
    """Opening without blocking and checking what was opened leaves no swap to race: a FIFO
    swapped in after a check would still block a plain open."""
    flags = os.O_RDONLY | os.O_NONBLOCK | (0 if allow_symlink else os.O_NOFOLLOW)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise OSError("is not a regular file")
        data = file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise OSError(f"is over {max_bytes} bytes")
    return data
