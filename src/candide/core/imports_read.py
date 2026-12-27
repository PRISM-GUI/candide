"""The modules that a program imports, with the files beside it that it imports too: what it will need, told before it fails without each."""

from __future__ import annotations

import ast
import itertools
import pathlib
import sys
from collections import deque
from collections.abc import Iterable, Iterator

from candide.core.files import read_regular

_MOST_FILES, _MOST_BYTES = 60, 200_000  # read while the window waits
_AS_IN_A_CELL = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
_WITHOUT_IT = {"ImportError", "ModuleNotFoundError", "Exception"}


def imported(texts: Iterable[str], folders: Iterable[pathlib.Path]) -> tuple[str, ...]:
    """The modules that are neither Python's own nor in `folders`, those where the program finds its own. One it can do without, or
    imports only once a function runs, is left out."""
    folders = tuple(folders)
    waiting: deque[tuple[str, pathlib.Path | None]] = deque((text, None) for text in texts)
    found: dict[str, None] = {}
    seen: set[pathlib.Path] = set()
    while waiting:
        text, beside = waiting.popleft()
        for above, name in _imports_in(text):
            parts = name.split(".")
            if above:
                own = _package_of(beside, above, folders)
            elif parts[0] in sys.stdlib_module_names:
                continue
            elif (own := _where(parts[0], folders)) is None:
                found[parts[0]] = None
            for file in _files_of(own, parts) if own is not None else ():
                if file not in seen and len(seen) < _MOST_FILES:
                    seen.add(file)
                    waiting.append((text_of(file), file.parent))
    return tuple(found)


def _where(name: str, folders: Iterable[pathlib.Path]) -> pathlib.Path | None:
    return next((folder for folder in folders if (folder / f"{name}.py").exists() or (folder / name).exists()), None)


def _package_of(beside: pathlib.Path | None, above: int, folders: Iterable[pathlib.Path]) -> pathlib.Path | None:
    """The folder that `above` dots name in a file of the folder `beside`; None outside of `folders`."""
    package = None if beside is None else next(itertools.islice((beside, *beside.parents), above - 1, None), None)
    return package if package is not None and any(package.is_relative_to(folder) for folder in folders) else None


def _files_of(folder: pathlib.Path, parts: list[str]) -> Iterator[pathlib.Path]:
    """What Python reads for a module: the `__init__.py` of each package on the way, then its own file."""
    for part in parts:
        if not (folder / part).is_dir():
            yield folder / f"{part}.py"
            return
        folder /= part
        yield folder / "__init__.py"


def text_of(file: pathlib.Path) -> str:
    """Of a file of the project; none of one that is not read."""
    try:
        return read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _imports_in(text: str) -> Iterator[tuple[int, str]]:
    """Each module, or name of a module, with the dots before it."""
    try:
        tree = compile(text, "<read>", "exec", _AS_IN_A_CELL)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return
    waiting = deque(tree.body)
    while waiting:
        node = waiting.popleft()
        if isinstance(node, ast.Import):
            yield from ((0, each.name) for each in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from ((node.level, ".".join(filter(None, (node.module, each.name)))) for each in node.names)
        elif isinstance(node, ast.If | ast.With) or (isinstance(node, ast.Try) and not any(map(_does_without, node.handlers))):
            waiting.extend(node.body)


def _does_without(handler: ast.ExceptHandler) -> bool:
    return handler.type is None or any(isinstance(node, ast.Name) and node.id in _WITHOUT_IT for node in ast.walk(handler.type))
