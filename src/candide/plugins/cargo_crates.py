"""Which of the crates of a folder is built: some, as `embassy`, have many side by side, and no `Cargo.toml` at the top."""

from __future__ import annotations

import json
import logging
import pathlib
from collections.abc import Iterable

from candide.core.files import read_json, write_atomic
from candide.core.workspace import is_vendored

_LOGGER = logging.getLogger(__name__)
_FILE = "Cargo.toml"
_SAVED = "cargo.kept"  # what Candide keeps of a build, as build_plugin writes it
_MOST_BYTES = 100_000
_APART = 1000  # of a folder that has thousands
_TRIED = frozenset({"examples", "tests", "fixtures", "benches", "templates"})  # their crates are made to be tried, not built


def crates_apart(files: Iterable[str]) -> list[str]:
    """The `Cargo.toml` of `files` that no other one stands above, nobody else's code left out, those of examples last."""
    manifests = [path for path in files if path.rpartition("/")[2] == _FILE and not is_vendored(path)]
    folders = {pathlib.PurePosixPath(path).parent for path in manifests}
    apart = [path for path in manifests if folders.isdisjoint(pathlib.PurePosixPath(path).parent.parents)]
    return sorted(apart, key=_tried_last)[:_APART]


def kept_crate(folder: pathlib.Path | None) -> str:
    """The crate that was chosen, by its `Cargo.toml`; "" for none, or for a file that says something else."""
    kept = _saved(folder).get("crate") if folder is not None else None
    return kept if isinstance(kept, str) else ""


def keep_crate(folder: pathlib.Path | None, path: str) -> None:
    """Build the crate of `path` from now on: kept beside what Candide knows of the project's build, for its next opening."""
    if folder is None:
        return
    try:
        write_atomic(folder / _SAVED, json.dumps({**_saved(folder), "crate": path}))
    except OSError:
        _LOGGER.exception("cannot keep the crate that is built")


def _saved(folder: pathlib.Path) -> dict:
    """What Candide wrote about the project's build; {} when it wrote nothing, or something else."""
    said = read_json(folder / _SAVED, _MOST_BYTES, allow_symlink=False)
    return said if isinstance(said, dict) else {}


def _tried_last(path: str) -> tuple[bool, str]:
    """The order of what is built: the crates of examples, tests, fixtures, benches and templates come last."""
    return bool(_TRIED.intersection(path.split("/")[:-1])), path
