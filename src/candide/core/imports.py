"""Extract file uses from Python imports and C/C++ #include lines."""

from __future__ import annotations

import ast
import posixpath
import re
import warnings
from collections.abc import Callable
from pathlib import PurePosixPath

PYTHON_SUFFIXES = frozenset({".py", ".pyi"})
CPP_SUFFIXES = frozenset(
    {
        ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
        ".ipp", ".inl", ".tcc", ".tpp", ".txx", ".inc", ".ixx", ".cppm",
    }
)

_INCLUDE_RE = re.compile(r'^\s*#\s*(?:include|import)\s*([<"])([^>"]+)[>"]')
_IF0_RE = re.compile(r"^\s*#\s*if\s+0\s*$")  # comments are already blanked
_IF_OPEN_RE = re.compile(r"^\s*#\s*if(?:n?def)?\b")
_ENDIF_RE = re.compile(r"^\s*#\s*endif\b")
_ELSE_RE = re.compile(r"^\s*#\s*el(if|se)\b")


def _strip_block_comment(line: str, in_comment: bool) -> tuple[str, bool]:
    """The line with its /* ... */ spans and its // tail blanked, and the comment state after it.
    simplify: string literals are not tokenised, so "/*" inside a string opens a comment;
    ceiling: such a string on a line before an include hides it; upgrade path: a lexer."""
    out: list[str] = []
    i = 0
    while True:
        if in_comment:
            end = line.find("*/", i)
            if end == -1:
                return "".join(out), True
            in_comment = False
            i = end + 2
        else:
            start = line.find("/*", i)
            line_comment = line.find("//", i)
            if line_comment != -1 and (start == -1 or line_comment < start):
                out.append(line[i:line_comment])
                return "".join(out), False
            if start == -1:
                out.append(line[i:])
                return "".join(out), False
            out.append(line[i:start])
            in_comment = True
            i = start + 2


def _dead_depth(code: str, depth: int) -> int:
    """The dead-region depth after one directive line inside it."""
    if depth == 1 and _ELSE_RE.match(code):
        return 0  # the #else/#elif branch is live
    if _IF_OPEN_RE.match(code):
        return depth + 1
    if _ENDIF_RE.match(code):
        return max(0, depth - 1)
    return depth


def _folder(path: str) -> str:
    parent = PurePosixPath(path).parent
    return "" if parent == PurePosixPath(".") else parent.as_posix()


def python_name(path: str) -> str | None:
    """The name a dotted import could match in `path`: its stem, or the package folder's name
    for an __init__.py; None for a non-module file."""
    if PurePosixPath(path).suffix.lower() not in PYTHON_SUFFIXES:
        return None
    stem = PurePosixPath(path).stem
    return PurePosixPath(path).parent.name if stem == "__init__" else stem


def _try_module(parts: list[str], bases: list[str], exists: Callable[[str], bool]) -> str | None:
    for base in bases:
        stem = "/".join([base, *parts]) if base else "/".join(parts)
        if exists(stem + ".py"):
            return stem + ".py"
        if exists(stem + "/__init__.py"):
            return stem + "/__init__.py"
    return None


def python_uses(
    path: str,
    text: str,
    roots: list[str],
    exists: Callable[[str], bool],
    unresolved: set[str] | None = None,
) -> list[tuple[int, str]]:
    # simplify: catch_warnings mutates a global filter stack and is not thread-safe before
    # 3.14; ceiling: two parses racing swap each other's filters; upgrade path: a 3.14-only
    # per-parse flag (or warnings._filters_mutated) once the floor is 3.14.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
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
                target = None
                for k in range(len(parts), 0, -1):
                    target = _try_module(parts[:k], roots, exists)
                    if target:
                        break
                    if unresolved is not None:
                        unresolved.add(".".join(parts[:k]))
                if target:
                    note(node.lineno - 1, target)
        elif isinstance(node, ast.ImportFrom):
            parts: list[str] = []
            if node.level:
                depth = len(folder.split("/")) if folder else 0
                if node.level - 1 > depth:
                    continue
                base = folder
                for _ in range(node.level - 1):
                    base = _folder(base)
                parts = base.split("/") if base else []
            if node.module:
                parts += node.module.split(".")
            names = [a.name for a in node.names if a.name != "*"]
            bases = [""] if node.level else roots
            missing_module = not names
            for name in names:
                tried = parts + [name]
                target = _try_module(tried, bases, exists)
                if target:
                    note(node.lineno - 1, target)
                else:
                    missing_module = True
                    if unresolved is not None:
                        unresolved.add(".".join(tried))
            if missing_module and parts:
                module = _try_module(parts, bases, exists)
                if module:
                    note(node.lineno - 1, module)
                elif unresolved is not None:
                    unresolved.add(".".join(parts))
    return [pair for pair in sorted(found)]


def include_uses(
    path: str,
    text: str,
    include_dirs: list[str],
    exists: Callable[[str], bool],
    unresolved: set[str] | None = None,
) -> list[tuple[int, str]]:
    folder = _folder(path)
    found: dict[tuple[int, str], None] = {}
    in_comment = False
    dead = 0
    for i, line in enumerate(text.split("\n")):
        code, in_comment = _strip_block_comment(line, in_comment)
        if dead:
            dead = _dead_depth(code, dead)
            continue
        if _IF0_RE.match(code):
            dead = 1
            continue
        m = _INCLUDE_RE.match(code)
        if not m:
            continue
        quote, name = m.groups()
        name = name.replace("\\", "/")
        if posixpath.isabs(name):
            continue
        bases = ([folder] if quote == '"' else []) + include_dirs
        resolved = False
        for base in bases:
            target = posixpath.normpath(f"{base}/{name}" if base else name)
            if target.startswith(".."):
                continue
            if exists(target) and target != path:
                found.setdefault((i, target), None)
                resolved = True
                break
        if not resolved and unresolved is not None:
            unresolved.add(name)
    return [pair for pair in sorted(found)]
