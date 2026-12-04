"""Writing a file so that a reader sees the old one or the new one, and nothing else."""

import os
import pathlib
import tempfile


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
