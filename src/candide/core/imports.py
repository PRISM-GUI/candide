"""Extract file uses from Python imports and C/C++ #include lines."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from pathlib import PurePosixPath

PYTHON_SUFFIXES = frozenset({".py"})
CPP_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"})

_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]+)[>"]')


def _folder(path: str) -> str:
    parent = PurePosixPath(path).parent
    return "" if parent == PurePosixPath(".") else parent.as_posix()


def _try_module(parts: list[str], bases: list[str], exists: Callable[[str], bool]) -> str | None:
    for base in bases:
        stem = "/".join([base, *parts]) if base else "/".join(parts)
        if exists(stem + ".py"):
            return stem + ".py"
        if exists(stem + "/__init__.py"):
            return stem + "/__init__.py"
    return None


def python_uses(
    path: str, text: str, roots: list[str], exists: Callable[[str], bool]
) -> list[tuple[int, str]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return []
    folder = _folder(path)
    found: dict[tuple[int, str], None] = {}

    def note(line: int, target: str) -> None:
        if target != path:
            found.setdefault((line, target), None)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                for k in range(len(parts), 0, -1):
                    target = _try_module(parts[:k], roots, exists)
                    if target:
                        break
                if target:
                    note(node.lineno - 1, target)
        elif isinstance(node, ast.ImportFrom):
            parts: list[str] = []
            if node.level:
                base = folder
                for _ in range(node.level - 1):
                    base = _folder(base)
                parts = base.split("/") if base else []
            if node.module:
                parts += node.module.split(".")
            names = [a.name for a in node.names if a.name != "*"]
            candidates = [parts + [n] for n in names] + ([parts] if parts else [])
            bases = [""] if node.level else roots
            for candidate in candidates:
                target = _try_module(candidate, bases, exists)
                if target:
                    note(node.lineno - 1, target)
                    break
    return [pair for pair in sorted(found)]


def include_uses(
    path: str, text: str, include_dirs: list[str], exists: Callable[[str], bool]
) -> list[tuple[int, str]]:
    folder = _folder(path)
    found: dict[tuple[int, str], None] = {}
    for i, line in enumerate(text.splitlines()):
        m = _INCLUDE_RE.match(line)
        if not m:
            continue
        quote, name = m.groups()
        bases = ([folder] if quote == '"' and folder else []) + include_dirs
        for base in bases:
            target = f"{base}/{name}" if base else name
            if exists(target) and target != path:
                found.setdefault((i, target), None)
                break
    return [pair for pair in sorted(found)]
