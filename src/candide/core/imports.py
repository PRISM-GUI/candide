"""Extract file uses from Python imports and C/C++ #include lines."""

from __future__ import annotations

import ast
import posixpath
import re
import warnings
from collections.abc import Callable, Iterator
from pathlib import PurePosixPath

PYTHON_SUFFIXES = frozenset({".py", ".pyi"})
CPP_SUFFIXES = frozenset(
    {
        ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
        ".ipp", ".inl", ".tcc", ".tpp", ".txx", ".inc", ".ixx", ".cppm",
    }
)

_INCLUDE_RE = re.compile(r'^\s*#\s*(?:include|import)\s*([<"])([^>"]+)[>"]')
# Raw strings, strings, characters and comments, whichever comes first: a mark inside another is text. What has
# no end takes the rest of the line, or of the file as the compiler does, and a character is short: nothing is read twice.
_RAW_STRING = r'(?<!\w)(?:u8|[uUL])?R"(?P<mark>[^\s()\\"]{0,16})\(.*?(?:\)(?P=mark)"|\Z)'
_COMMENT = r"//(?:\\\n|[^\n])*+|/\*.*?(?:\*/|\Z)"
_STRING = r'"(?:\\.|[^"\\\n])*+(?:"|\\?$)'
_CHARACTER = r"'(?:\\.|[^'\\\n]){1,8}+'"
_TOKEN_RE = re.compile(f"(?P<blank>{_RAW_STRING}|{_COMMENT})|{_STRING}|{_CHARACTER}", re.DOTALL | re.MULTILINE)
_IF0_RE = re.compile(r"^\s*#\s*if\s+0\s*$")  # comments are already blanked
_IF_OPEN_RE = re.compile(r"^\s*#\s*if(?:n?def)?\b")
_ENDIF_RE = re.compile(r"^\s*#\s*endif\b")
_ELSE_RE = re.compile(r"^\s*#\s*el(if|se)\b")


def _without_comments(text: str) -> str:
    """The text without its comments and its raw strings, each line still at its place."""
    return _TOKEN_RE.sub(lambda m: " " + "\n" * m[0].count("\n") if m["blank"] else m[0], text)


def _dead_depth(code: str, depth: int) -> int:
    """The dead-region depth after one directive line inside it."""
    if depth == 1 and _ELSE_RE.match(code):
        return 0  # the #else/#elif branch is live
    if _IF_OPEN_RE.match(code):
        return depth + 1
    if _ENDIF_RE.match(code):
        return max(0, depth - 1)
    return depth


def folder_of(path: str) -> str:
    parent = PurePosixPath(path).parent
    return "" if parent == PurePosixPath(".") else parent.as_posix()


def python_name(path: str) -> str | None:
    """The name a dotted import could match in `path`: its stem, or the package folder's name
    for an __init__.py; None for a non-module file."""
    if PurePosixPath(path).suffix.lower() not in PYTHON_SUFFIXES:
        return None
    stem = PurePosixPath(path).stem
    return PurePosixPath(path).parent.name if stem == "__init__" else stem


def try_module(parts: list[str], bases: list[str], exists: Callable[[str], bool]) -> str | None:
    for base in bases:
        stem = "/".join([base, *parts]) if base else "/".join(parts)
        if exists(stem + ".py"):
            return stem + ".py"
        if exists(stem + "/__init__.py"):
            return stem + "/__init__.py"
    return None


def parsed(text: str) -> ast.Module | None:
    # simplify: catch_warnings mutates a global filter stack and is not thread-safe before
    # 3.14; ceiling: two parses racing swap each other's filters; upgrade path: a 3.14-only
    # per-parse flag (or warnings._filters_mutated) once the floor is 3.14.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            return ast.parse(text)
        except (SyntaxError, ValueError, MemoryError, RecursionError):
            return None


def from_parts(node: ast.ImportFrom, folder: str) -> list[str] | None:
    """The module a `from` line in `folder` names: from the project's folder when it is relative, from an
    import root otherwise. None above the project."""
    parts: list[str] = []
    if node.level:
        above = folder.split("/") if folder else []
        if node.level - 1 > len(above):
            return None
        parts = above[: len(above) - node.level + 1]
    return parts + (node.module.split(".") if node.module else [])


def python_roots(is_folder: Callable[[str], bool]) -> list[str]:
    return ["", "src"] if is_folder("src") else [""]


def python_uses(
    path: str,
    text: str,
    roots: list[str],
    exists: Callable[[str], bool],
    unresolved: set[str] | None = None,
) -> list[tuple[int, str]]:
    tree = parsed(text)
    if tree is None:
        return []
    folder = folder_of(path)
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
                    target = try_module(parts[:k], roots, exists)
                    if target:
                        break
                    if unresolved is not None:
                        unresolved.add(".".join(parts[:k]))
                if target:
                    note(node.lineno - 1, target)
        elif isinstance(node, ast.ImportFrom):
            parts = from_parts(node, folder)
            if parts is None:
                continue
            names = [a.name for a in node.names if a.name != "*"]
            bases = [""] if node.level else roots
            missing_module = not names
            for name in names:
                tried = parts + [name]
                target = try_module(tried, bases, exists)
                if target:
                    note(node.lineno - 1, target)
                else:
                    missing_module = True
                    if unresolved is not None:
                        unresolved.add(".".join(tried))
            if missing_module and parts:
                module = try_module(parts, bases, exists)
                if module:
                    note(node.lineno - 1, module)
                elif unresolved is not None:
                    unresolved.add(".".join(parts))
    return [pair for pair in sorted(found)]


def includes(text: str) -> Iterator[tuple[int, str, str]]:
    """The (0-based line, `"` or `<`, name) of each #include, those in comments and in `#if 0` left out."""
    dead = 0
    for i, code in enumerate(_without_comments(text).split("\n")):
        if dead:
            dead = _dead_depth(code, dead)
        elif _IF0_RE.match(code):
            dead = 1
        elif m := _INCLUDE_RE.match(code):
            yield i, m[1], m[2]


def include_uses(
    path: str,
    text: str,
    include_dirs: list[str],
    exists: Callable[[str], bool],
    unresolved: set[str] | None = None,
) -> list[tuple[int, str]]:
    folder = folder_of(path)
    found: dict[tuple[int, str], None] = {}
    for i, quote, name in includes(text):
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
