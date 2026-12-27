"""The modules that a program imports, with the files beside it that it imports too: what it will need, told before it fails without each."""

from __future__ import annotations

import ast
import pathlib
import sys
from collections import deque
from collections.abc import Iterable, Iterator

from candide.core.files import read_regular

_MOST_FILES, _MOST_BYTES = 30, 200_000  # read while the window waits
_AS_IN_A_CELL = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
_WITHOUT_IT = {"ImportError", "ModuleNotFoundError", "Exception"}


def imported(texts: Iterable[str], folders: Iterable[pathlib.Path]) -> tuple[str, ...]:
    """The modules that are neither Python's own nor in `folders`, those where the program finds its own. One it can do without, or
    imports only once a function runs, is left out."""
    folders, waiting = tuple(folders), deque(texts)
    found: dict[str, None] = {}
    seen: set[str] = set()
    while waiting:
        for name in _imports_in(waiting.popleft()):
            if name in seen or name in sys.stdlib_module_names:
                continue
            seen.add(name)
            own = next((folder / each for folder in folders for each in (f"{name}.py", name) if (folder / each).exists()), None)
            if own is None:
                found[name] = None
            elif len(seen) - len(found) <= _MOST_FILES:
                waiting.append(text_of(own if own.suffix else own / "__init__.py"))
    return tuple(found)


def text_of(file: pathlib.Path) -> str:
    """Of a file of the project; none of one that is not read."""
    try:
        return read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _imports_in(text: str) -> Iterator[str]:
    try:
        tree = compile(text, "<read>", "exec", _AS_IN_A_CELL)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return
    waiting = deque(tree.body)
    while waiting:
        node = waiting.popleft()
        if isinstance(node, ast.Import):
            yield from (each.name.partition(".")[0] for each in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.partition(".")[0]
        elif isinstance(node, ast.If | ast.With) or (isinstance(node, ast.Try) and not any(map(_does_without, node.handlers))):
            waiting.extend(node.body)


def _does_without(handler: ast.ExceptHandler) -> bool:
    return handler.type is None or any(isinstance(node, ast.Name) and node.id in _WITHOUT_IT for node in ast.walk(handler.type))
