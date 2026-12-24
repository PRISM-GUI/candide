"""Python modules named in strings, once a file or a folder has another name: `mock.patch("pkg.a.f")`, and the
entry points, the tools' modules and the paths in a pyproject.toml or a setup.cfg."""

from __future__ import annotations

import ast
import functools
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import PurePosixPath

from candide.core.code_model import TextEdit
from candide.core.file_moves import moved
from candide.core.imports import PYTHON_SUFFIXES, folder_of, parsed
from candide.core.location import Position, Range
from candide.core.python_moves import Left, Modules, names_of, utf16

_DOTTED = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::[\w.]+)?")
_CONFIGURATIONS = {
    "pyproject.toml": re.compile(r"""(?P<quote>["'])(?P<name>[^"'\n]+)(?P=quote)"""),
    "setup.cfg": re.compile(r"=[ \t]*(?P<name>[\w.]+:[\w.]+)"),
}


def string_edits(files: Iterable[str], read: Callable[[str], str | None], old: str, new: str) -> tuple[list[TextEdit], list[str]]:
    """The edits, which name the files as they were, and the files with a name left to change by hand."""
    files = list(files)
    sources = [path for path in files if _is_python(path)]
    going = [path for path in sources if moved(path, old, new)]
    if not going:
        return [], []
    named, names = names_of(going), _Names(Modules(sources, old, new), read)
    edits, left = [], []
    for path in files:
        configuration = _CONFIGURATIONS.get(PurePosixPath(path).name)
        text = read(path) if configuration or _is_python(path) else None
        if text is None or not named.search(text):
            continue
        found = _configured(configuration, text) if configuration else _strings(text)
        now = functools.partial(names.configured, folder=folder_of(path)) if configuration else names.now
        for place, before in found:
            after = now(before)
            if after is None:
                left.append(path)
            elif after != before:
                edits.append(TextEdit(path, place, after))
    return edits, list(dict.fromkeys(left))


def _is_python(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in PYTHON_SUFFIXES


class _Names:
    def __init__(self, modules: Modules, read: Callable[[str], str | None]):
        self._modules = modules
        self._defined = functools.cache(lambda path: _defined_in(read(path) or ""))

    def configured(self, name: str, folder: str) -> str | None:
        """A path from the file's folder, or a module."""
        path = f"{folder}/{name}" if folder else name
        after = moved(path, self._modules.old, self._modules.new)
        return after.removeprefix(f"{folder}/") if after else self.now(name)

    def now(self, name: str) -> str | None:
        """What `name` becomes: itself when it stays, None when it may name what moved and only the user can tell."""
        if not _DOTTED.fullmatch(name):
            return name
        module, colon, inside = name.partition(":")
        parts = module.split(".")
        found = self._modules.longest(parts, self._modules.roots)
        if found is None or (len(parts) == 1 and not colon):  # one word can be anything
            return name
        base, path, length = found
        try:
            now = [*self._modules.dotted(base, path), *parts[length:]]
        except Left:
            return None if self._modules.goes(path) else name
        if now == parts:
            return name
        if length == len(parts) or parts[length] in self._defined(path):
            return ".".join(now) + colon + inside
        return None if length > 1 else name


def _defined_in(text: str) -> frozenset[str]:
    """What another file can find in a module."""
    tree = parsed(text)
    return frozenset(name for node in ast.walk(tree) for name in _bound(node)) if tree is not None else frozenset()


def _bound(node: ast.AST) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.alias):
        return [node.asname or node.name.partition(".")[0]]
    return [node.id] if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) else []


def _strings(text: str) -> Iterator[tuple[Range, str]]:
    """Each string that is a dotted name, where it is between its quotes. One put together of parts, or
    written with escapes, is passed over."""
    tree, lines = parsed(text), text.split("\n")
    for node in ast.walk(tree) if tree is not None else ():
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str) and _DOTTED.fullmatch(node.value)):
            continue
        line = lines[node.lineno - 1].encode()
        code = line[node.col_offset : node.end_col_offset].decode(errors="replace")
        if node.lineno == node.end_lineno and code.count(node.value) == 1:
            yield _span(node.lineno - 1, line[: node.col_offset].decode() + code[: code.index(node.value)], node.value), node.value


def _configured(pattern: re.Pattern, text: str) -> Iterator[tuple[Range, str]]:
    for number, line in enumerate(text.split("\n")):
        for match in pattern.finditer(line) if not line.lstrip().startswith("#") else ():
            yield _span(number, line[: match.start("name")], match["name"]), match["name"]


def _span(line: int, before: str, name: str) -> Range:
    start = utf16(before)
    return Range(Position(line, start), Position(line, start + utf16(name)))
