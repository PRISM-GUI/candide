"""What teaches Candide something new without code: a small TOML file for each language, board, build system or version control. Ours are in
the package; the user's own go in the same folder beside settings.toml, and one with the name of ours takes its place."""

from __future__ import annotations

import pathlib
import tomllib
from collections.abc import Callable
from typing import TypeVar

from candide.core.trust import user_settings

T = TypeVar("T")
_OURS = pathlib.Path(__file__).parent.parent


def own_folder(kind: str) -> pathlib.Path:
    return user_settings() / kind


def files_of(kind: str) -> dict[str, pathlib.Path]:
    """By name, `kind` a folder: "languages", "boards/mcu"..."""
    return {path.stem: path for folder in (_OURS / kind, own_folder(kind)) for path in sorted(folder.glob("*.toml"))}


def is_own(kind: str, path: pathlib.Path) -> bool:
    return path.parent == own_folder(kind)


def read_all(kind: str, make: Callable[[str, dict], T]) -> tuple[dict[str, T], list[tuple[str, str]]]:
    """What `make` does of the name and the content of each; and the files of the user that cannot be used, each with why."""
    made: dict[str, T] = {}
    wrong: list[tuple[str, str]] = []
    for name, path in files_of(kind).items():
        try:
            made[name] = make(name, tomllib.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, KeyError) as error:
            if not is_own(kind, path):
                raise
            wrong.append((f"{kind}/{path.name}", _in_a_line(error)))
    return made, wrong


def _in_a_line(error: Exception) -> str:
    said = f"it has no {error}" if isinstance(error, KeyError) else str(error)
    return " ".join(said.split())
