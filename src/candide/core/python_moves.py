"""The import lines a Python file or folder leaves behind when it goes to another folder, and its own."""

from __future__ import annotations

import ast
import collections
import functools
import keyword
import re
from collections.abc import Callable, Iterable
from pathlib import PurePosixPath
from typing import NamedTuple

from candide.core.code_model import TextEdit
from candide.core.file_moves import moved
from candide.core.imports import PYTHON_SUFFIXES, folder_of, from_parts, parsed, python_name, python_roots, try_module
from candide.core.location import Position, Range

_FROM = re.compile(r"from\b[^#]*?\bimport\b")
_WORD = re.compile(r"[^\W\d]\w*")
_Dotted = tuple[str, ...]


class Left(Exception):
    """An import that no edit could put right."""


class _Change(NamedTuple):
    node: ast.AST
    text: str
    header: bool = False  # `from ... import` only, not the names after it


class _Name(NamedTuple):
    where: str | None  # what follows `from`; None: the name is a module at the top, `import name`
    name: str
    asname: str | None

    def said(self) -> str:
        return f"{self.name} as {self.asname}" if self.asname else self.name


def import_edits(files: Iterable[str], read: Callable[[str], str | None], old: str, new: str) -> tuple[list[TextEdit], list[str]]:
    """The edits, which name the files as they were, and the files with an import left to change by hand."""
    sources = [path for path in files if PurePosixPath(path).suffix.lower() in PYTHON_SUFFIXES]
    going = [path for path in sources if moved(path, old, new)]
    if not going:
        return [], []
    named = names_of(going)
    modules = Modules(sources, old, new)
    edits, left = [], []
    for path in sources:
        text = read(path)
        if text is None or not (moved(path, old, new) or named.search(text)):
            continue
        tree = parsed(text)
        if tree is None:
            if re.search(rf"^\s*(?:import|from)\b.*{named.pattern}", text, re.MULTILINE):
                left.append(path)
            continue
        some, all_done = _File(path, text, tree, modules).edits()
        edits += some
        if not all_done:
            left.append(path)
    return edits, left


def names_of(going: Iterable[str]) -> re.Pattern:
    """What a text that names one of these files has in it."""
    names = "|".join(sorted({re.escape(python_name(path) or "") for path in going}))
    return re.compile(rf"\b(?:{names})\b")


class Modules:
    """The project's modules, before and after."""

    def __init__(self, sources: list[str], old: str, new: str):
        self.old, self.new = old, new
        self._files = frozenset(sources)
        self.roots = python_roots(lambda folder: any(path.startswith(f"{folder}/") for path in sources))

    def after(self, path: str) -> str:
        return moved(path, self.old, self.new) or path

    def goes(self, path: str) -> bool:
        return moved(path, self.old, self.new) is not None

    def holds_scripts(self, folder: str) -> bool:
        """Whether its files can import each other by their bare names. In a package, `import time` is Python's."""
        return folder not in self.roots and f"{folder}/__init__.py" not in self._files

    def find(self, parts: list[str], bases: list[str]) -> tuple[str, str] | None:
        """The base it was found from, and its file."""
        for base in bases if parts else []:
            path = try_module(parts, [base], self._files.__contains__)
            if path is not None:
                return base, path
        return None

    def longest(self, parts: list[str], bases: list[str]) -> tuple[str, str, int] | None:
        """The same of the longest start of `parts` that is a module, and how many of them it takes."""
        for length in range(len(parts), 0, -1):
            if found := self.find(parts[:length], bases):
                return *found, length
        return None

    def dotted(self, base: str, path: str, own: str | None = None) -> _Dotted:
        """How an absolute import names `path`, a file of before found from `base`, once it moved. `own`: the
        folder of the script that imports it, when it was found beside it."""
        bases = self.roots if own is None else [*self.roots, own]
        after = self.after(path)
        if base in self.roots and base != _deepest(path, self.roots) and _under(after, base):
            return _parts(after, base)  # `src.a`: as it was written
        return _parts(after, _deepest(after, bases))


def _under(path: str, base: str) -> bool:
    return not base or path.startswith(f"{base}/")


def _deepest(path: str, bases: list[str]) -> str:
    return max((base for base in bases if _under(path, base)), key=len)


def _parts(path: str, base: str) -> _Dotted:
    parts = PurePosixPath(path).with_suffix("").relative_to(base or ".").parts
    parts = parts[:-1] if parts[-1] == "__init__" else parts
    if not parts or not all(part.isidentifier() and not keyword.iskeyword(part) for part in parts):
        raise Left
    return parts


class _File:
    def __init__(self, path: str, text: str, tree: ast.Module, modules: Modules):
        self._path, self._tree, self._modules = path, tree, modules
        self._lines = text.split("\n")
        self._folder = folder_of(path)
        self._new_folder = folder_of(modules.after(path))
        self._bases = [*modules.roots, *([self._folder] if modules.holds_scripts(self._folder) else [])]
        self._renamed: dict[str, str] = {}  # what `import a.b` binds, as the code says it: before, after

    def edits(self) -> tuple[list[TextEdit], bool]:
        changes, all_done = [], True
        for node in ast.walk(self._tree):
            find = _FINDERS.get(type(node))
            if find is None:
                continue
            try:
                changes += find(self, node)
            except Left:
                all_done = False
        changes += self._uses()
        return [self._edit(change) for change in changes], all_done

    def _import(self, node: ast.Import) -> list[_Change]:
        changes, renamed = [], {}
        for alias in node.names:
            parts = alias.name.split(".")
            now = self._import_now(parts)
            if now is None:
                continue
            if alias.asname is None and len(parts) == 1:
                if len(node.names) == 1 and len(now) > 1 and now[-1] == parts[0]:
                    return [_Change(node, f"from {'.'.join(now[:-1])} import {now[-1]}")]
                asname = parts[0] if len(now) > 1 or not self._can_rename(parts[0], now[0]) else None
                changes.append(_Change(alias, _Name(None, ".".join(now), asname).said()))
                renamed |= {parts[0]: now[0]} if asname is None else {}
                continue
            changes.append(_Change(alias, _Name(None, ".".join(now), alias.asname).said()))
            if alias.asname is None:
                renamed |= self._bound(parts)
        if renamed and self._is_rebound({name.split(".")[0] for name in renamed}):
            raise Left
        self._renamed |= renamed
        return changes

    def _import_now(self, parts: list[str]) -> _Dotted | None:
        """None when it stays."""
        found = self._modules.longest(parts, self._bases)
        if found is None:
            return None
        base, path, length = found
        now = (*self._absolute(base, path), *parts[length:])
        return now if now != tuple(parts) else None

    def _bound(self, parts: list[str]) -> dict[str, str]:
        """`import a.b` binds `a`, and the code says `a.b`: each that went elsewhere."""
        names = {}
        for length in range(1, len(parts) + 1):
            found = self._modules.find(parts[:length], self._bases)
            if found is not None:
                names[".".join(parts[:length])] = ".".join(self._absolute(*found))
        return {before: after for before, after in names.items() if before != after}

    def _absolute(self, base: str, path: str) -> _Dotted:
        return self._modules.dotted(base, path, None if base in self._modules.roots else self._new_folder)

    def _can_rename(self, before: str, after: str) -> bool:
        """Whether the code below can say `after` where it says `before`: the first means this import only, the
        second nothing yet, and no other file finds the first in here."""
        words = self._words
        return PurePosixPath(self._path).stem != "__init__" and words[before] == 1 and not words[after] and not self._is_rebound({before})

    @functools.cached_property
    def _words(self) -> collections.Counter[str]:
        """How often the file gives a meaning to each name, or has it in a string."""
        return collections.Counter(word for node in ast.walk(self._tree) for word in _words_in(node))

    def _is_rebound(self, names: set[str]) -> bool:
        """Whether the code gives one of them another meaning somewhere."""
        return any(
            (isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load) and node.id in names)
            or (isinstance(node, ast.arg) and node.arg in names)
            for node in ast.walk(self._tree)
        )

    def _from(self, node: ast.ImportFrom) -> list[_Change]:
        parts = from_parts(node, self._folder)
        if parts is None:
            return []
        before = "." * node.level + (node.module or "")
        names = [self._from_now(node, parts, before, alias) for alias in node.names]
        if all(now == _Name(before, alias.name, alias.asname) for now, alias in zip(names, node.names)):
            return []
        wheres = list(dict.fromkeys(now.where for now in names))
        if len(wheres) > 1 or wheres == [None]:
            split = self._split(node, wheres, names)
            self._renamed |= _new_names(node, names)
            return [_Change(node, split)]
        self._renamed |= _new_names(node, names)
        header = [_Change(node, f"from {wheres[0]} import", header=True)] if wheres[0] != before else []
        return header + [_Change(alias, now.said()) for now, alias in zip(names, node.names) if now.name != alias.name]

    def _from_now(self, node: ast.ImportFrom, parts: list[str], before: str, alias: ast.alias) -> _Name:
        same = _Name(before, alias.name, alias.asname)
        bases = [""] if node.level else self._bases
        module = self._modules.find([*parts, alias.name], bases) if alias.name != "*" else None
        found = module or self._modules.find(parts, bases)
        if found is None or not (self._modules.goes(found[1]) or self._modules.goes(self._path)):
            return same
        if module is None:
            return _Name(self._where(node, found, 0), alias.name, alias.asname)
        name = _parts(self._modules.after(found[1]), "")[-1]
        stays = name == alias.name or self._can_rename(alias.name, name)
        return _Name(self._where(node, found, 1), name, alias.asname or (None if stays else alias.name))

    def _where(self, node: ast.ImportFrom, found: tuple[str, str], less: int) -> str | None:
        """What `from` says of the module, or of the package it is in when `less` is 1."""
        if not node.level:
            now = self._absolute(*found)
            return ".".join(now[: len(now) - less]) or None
        parts = _parts(self._modules.after(found[1]), "")
        parts = parts[: len(parts) - less]
        above = tuple(self._new_folder.split("/")) if self._new_folder else ()
        shared = 0
        while shared < min(len(parts), len(above)) and parts[shared] == above[shared]:
            shared += 1
        if "/".join(above[:shared]) in self._modules.roots:  # `..` would leave the package
            now = self._modules.dotted("", found[1])
            return ".".join(now[: len(now) - less]) or None
        return "." * (len(above) - shared + 1) + ".".join(parts[shared:])

    def _split(self, node: ast.ImportFrom, wheres: list[str | None], names: list[_Name]) -> str:
        """One line for each place its names went to."""
        if "#" in self._source(node):
            raise Left
        before = self._lines[node.lineno - 1].encode()[: node.col_offset].decode()
        between = "; " if before.strip() else f"\n{before}"
        lines = []
        for where in wheres:
            said = ", ".join(now.said() for now in names if now.where == where)
            lines.append(f"import {said}" if where is None else f"from {where} import {said}")
        return between.join(lines)

    def _uses(self) -> list[_Change]:
        """The longest name first: `a.b` before the `a` in it."""
        found, waiting = [], [self._tree] if self._renamed else []
        while waiting:
            node = waiting.pop()
            instead = self._renamed.get(_name_in(node))
            if instead is not None:
                found.append(_Change(node, instead))
            else:
                waiting.extend(ast.iter_child_nodes(node))
        return found

    def _source(self, node: ast.AST) -> str:
        lines = [line.encode() for line in self._lines[node.lineno - 1 : node.end_lineno]]
        lines[-1] = lines[-1][: node.end_col_offset]
        return b"\n".join(lines)[node.col_offset :].decode()

    def _edit(self, change: _Change) -> TextEdit:
        node = change.node
        start = self._at(node.lineno - 1, node.col_offset)
        end = self._at(node.end_lineno - 1, node.end_col_offset)
        if change.header:
            header = _FROM.match(self._source(node))[0].split("\n")
            line = node.lineno - 1 + len(header) - 1
            end = Position(line, utf16(header[-1]) + (start.character if len(header) == 1 else 0))
        return TextEdit(self._path, Range(start, end), change.text)

    def _at(self, line: int, column: int) -> Position:
        return Position(line, utf16(self._lines[line].encode()[:column].decode()))


def _new_names(node: ast.ImportFrom, names: list[_Name]) -> dict[str, str]:
    return {alias.name: now.name for now, alias in zip(names, node.names) if not now.asname and now.name != alias.name}


def _words_in(node: ast.AST) -> list[str]:
    """What it binds, or says in a string: `__all__`, getattr and annotations go by it."""
    if isinstance(node, ast.alias):
        return [node.asname or node.name.partition(".")[0]]
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return node.names
    if isinstance(node, ast.Constant):
        return _WORD.findall(node.value) if isinstance(node.value, str) and "\n" not in node.value else []
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return []
    fields = (getattr(node, field, None) for field in ("id", "arg", "name", "rest"))
    return [field for field in fields if isinstance(field, str)]


_FINDERS = {ast.Import: _File._import, ast.ImportFrom: _File._from}


def _name_in(node: ast.AST) -> str:
    """`a.b.c` as the code says it, "" for anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def utf16(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2
