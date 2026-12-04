"""Writing a file so that a reader sees the old one or the new one, and nothing else."""

import json
import logging
import os
import pathlib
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
    missing; one warning when it is too big, a forbidden symlink, unreadable, not JSON, or so
    deeply nested that parsing it overflows the stack."""
    try:
        if not allow_symlink and path.is_symlink():
            raise OSError("is a symlink")
        if path.stat().st_size > max_bytes:
            raise OSError(f"is over {max_bytes} bytes")
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        _LOGGER.warning("ignoring %s: %s", path, error)
        return None
