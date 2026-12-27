"""A Python file that imports from its own package (`from . import main`) runs as `python -m package.file`: run by its path it belongs to no package,
and Python refuses these imports."""

from __future__ import annotations

import ast
import os
import pathlib
import warnings
from collections.abc import Iterator
from typing import NamedTuple

from candide.core.files import project_text


class Module(NamedTuple):
    name: str  # package.file
    folder: pathlib.Path  # where the package is

    def importable(self, env: dict[str, str]) -> dict[str, str]:
        """`env`, with which Python finds the package too; what a build made of it comes first."""
        before = env.get("PYTHONPATH") or os.environ.get("PYTHONPATH")
        return {**env, "PYTHONPATH": os.pathsep.join([*([before] if before else []), str(self.folder)])}


def as_module(root: pathlib.Path, path: str) -> Module | None:
    """None for a file that runs by its path."""
    file = pathlib.PurePosixPath(path)
    if file.suffix != ".py" or file.is_absolute() or file.stem == "__init__":
        return None
    above = _levels(project_text(root, {}, path) or "")
    return name_and_folder(root, file, above) if above else None


def name_and_folder(root: pathlib.Path, file: pathlib.PurePosixPath, above: int = 0) -> Module | None:
    """None when its name is none for `import`. `above`: how many folders up are packages at least, whether they say so or not."""
    folders = file.parent.parts
    packages = max(above, _packages(root, folders))
    names = (*folders[len(folders) - packages :], file.stem)
    if packages > len(folders) or not all(name.isidentifier() for name in names):
        return None
    return Module(".".join(names), root.joinpath(*folders[: len(folders) - packages]))


def _levels(text: str) -> int:
    """How many folders up its imports reach: 1 for `from .part import a`, 0 when none is relative."""
    try:
        with warnings.catch_warnings(action="ignore"):
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return 0
    return max((node.level for node in _needed(tree) if isinstance(node, ast.ImportFrom)), default=0)


def _needed(tree: ast.AST) -> Iterator[ast.AST]:
    """Without what a file run by its path does without: `try: from .a import b`, and imports for a type checker."""
    waiting = [tree]
    while waiting:
        node = waiting.pop()
        yield node
        if isinstance(node, ast.Try) and node.handlers:
            waiting += [*node.handlers, *node.orelse, *node.finalbody]
        elif isinstance(node, ast.If) and "TYPE_CHECKING" in ast.dump(node.test):
            waiting += node.orelse
        else:
            waiting += ast.iter_child_nodes(node)


def _packages(root: pathlib.Path, folders: tuple[str, ...]) -> int:
    """How many of the folders, from the file's own up, are packages one in the other."""
    count = 0
    while count < len(folders) and root.joinpath(*folders[: len(folders) - count], "__init__.py").is_file():
        count += 1
    return count
