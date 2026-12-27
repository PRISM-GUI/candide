"""The packages of a uv workspace: several Python packages in one repository, that need each other as they are there and not as PyPI has them.
https://docs.astral.sh/uv/concepts/projects/workspaces"""

from __future__ import annotations

import itertools
import pathlib
import re
from collections.abc import Callable

_PATTERN = re.compile(r"[\w.*?-]+(?:/[\w.*?-]+){0,2}/?")  # of folders below; deeper ones would be long to look for
_FOLDER = re.compile(r"\w[\w.-]*(?:/\w[\w.-]*){0,2}")  # goes into commands, also ones that are pasted: never an option
_MOST = 200


def is_workspace(said: dict) -> bool:
    """`said`: what the pyproject.toml of its top folder says."""
    return bool(_patterns(said, "members"))


def members(root: pathlib.Path, said: dict, read: Callable[[pathlib.Path], dict]) -> tuple[str, ...]:
    """The folders of its packages that can be installed, from `root`. `read`: gives what the pyproject.toml of a folder says."""
    without = set(_found(root, _patterns(said, "exclude")))
    return tuple(folder for folder in _found(root, _patterns(said, "members")) if folder not in without and _is_package(read(root / folder)))


def is_plain(folder: str) -> bool:
    """Whether it can go in a command."""
    return _FOLDER.fullmatch(folder) is not None


def _patterns(said: object, name: str) -> list[str]:
    for part in ("tool", "uv", "workspace", name):
        said = said.get(part) if isinstance(said, dict) else None
    texts = [each for each in said if isinstance(each, str)] if isinstance(said, list) else []
    return [text for text in texts if _PATTERN.fullmatch(text) and "**" not in text and ".." not in text]


def _found(root: pathlib.Path, patterns: list[str]) -> list[str]:
    found = itertools.islice((path for pattern in patterns for path in root.glob(pattern)), 10 * _MOST)
    own = {path.relative_to(root).as_posix() for path in found if path.is_dir() and path.resolve() == root.resolve() / path.relative_to(root)}
    return sorted(filter(is_plain, own))[:_MOST]


def _is_package(said: dict) -> bool:
    system = said.get("build-system")
    return isinstance(said.get("project"), dict) and isinstance(system, dict) and bool(system.get("build-backend"))
