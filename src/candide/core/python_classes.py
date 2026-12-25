"""The classes of a Python project made from another of its classes, read from the sources: basedpyright does not
tell them. Nothing of the project runs, so a base that is computed (`class A(make())`) is not followed."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterable, Iterator
from functools import cached_property
from pathlib import PurePosixPath
from typing import NamedTuple

from candide.core.code_model import HierarchyItem, Unavailable
from candide.core.imports import PYTHON_SUFFIXES, folder_of, from_parts, parsed, python_roots, try_module
from candide.core.location import Location, Position, Range

_CLASS = re.compile(r"class\s+")
_HAS_BASES = re.compile(r"^[^\S\n]*class\s+\w+\s*[(\[]", re.MULTILINE)
_WORD = re.compile(r"\w+")
_AS = re.compile(r"\b(\w++)\s++as\s++(\w++)")
_GIVEN = re.compile(r"^[^\S\n]*+(\w++)[^=\n]*+=[^\S\n]*+(?:\w++\.)*+(\w++)", re.MULTILINE)
_DEEPEST = 40  # names that stand for another, one after the other


class _Class(NamedTuple):
    path: str
    node: ast.ClassDef
    scopes: tuple[ast.AST, ...]  # what is around it, the nearest first


class _Package(NamedTuple):
    """A module, or a folder of them."""

    parts: tuple[str, ...]
    path: str | None
    bases: tuple[str, ...]  # the folders it may be in


_Meaning = _Class | _Package
Binding = ast.ClassDef | ast.expr | tuple[ast.Import | ast.ImportFrom, ast.alias]


def subclasses(
    files: Iterable[str], read: Callable[[str], str | None], path: str, line: int, stopped: Callable[[], bool] = lambda: False,
) -> list[HierarchyItem]:
    """The classes that name the one at `line` (from 0) of `path` among their bases. [] where no class starts.
    `stopped` is asked between two files."""
    def read_on(other: str) -> str | None:
        if stopped():
            raise Unavailable("the language server was stopped")
        return read(other)

    project = _Project(files, read_on)
    if path not in project.files:
        raise Unavailable("only the classes made from one of the project's own are known")
    if (module := project.module(path)) is None:
        raise Unavailable(f"cannot parse {path}")
    target = next((each.node for each in module.classes if each.node.lineno - 1 == line), None)
    if target is None:
        return []
    found, unread = [], []
    for other in project.may_name(target.name):
        if stopped():
            raise Unavailable("the language server was stopped")
        if (reader := project.module(other)) is None:
            unread.append(other)
            continue
        found += [_item(reader, each) for each in reader.classes if project.is_made_from(each, path, target)]
    if unread and not found:
        raise Unavailable(f"cannot parse {unread[0]}, which may have some")
    return found


def _item(module: _Module, found: _Class) -> HierarchyItem:
    line = found.node.lineno - 1
    text = module.lines[line]
    start = _CLASS.match(text, len(text.encode()[: found.node.col_offset].decode())).end()
    first, last = (len(text[:column].encode("utf-16-le")) // 2 for column in (start, start + len(found.node.name)))
    return HierarchyItem(found.node.name, "class", Location(module.path, Range(Position(line, first), Position(line, last))))


class _Module:
    def __init__(self, path: str, text: str, tree: ast.Module):
        self.path, self.tree = path, tree
        self.lines = text.split("\n")
        self._names: dict[int, dict[str, list[Binding]]] = {}

    @cached_property
    def classes(self) -> list[_Class]:
        return list(_classes(self.path, self.tree, (self.tree,)))

    def named(self, scope: ast.AST, name: str) -> list[Binding]:
        """What `name` is given in the lines of `scope` itself."""
        if id(scope) not in self._names:
            names = self._names[id(scope)] = {}
            for own, binding in _bindings(scope):
                names.setdefault(own, []).append(binding)
        return self._names[id(scope)].get(name, [])


_SCOPES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _classes(path: str, node: ast.AST, scopes: tuple[ast.AST, ...]) -> Iterator[_Class]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            yield _Class(path, child, scopes)
        if isinstance(child, _SCOPES):
            around = scopes[1:] if isinstance(scopes[0], ast.ClassDef) else scopes  # a class's names are not seen in its methods
            yield from _classes(path, child, (child, *around))
        elif isinstance(child, ast.stmt | ast.ExceptHandler | ast.match_case):
            yield from _classes(path, child, scopes)


def _bindings(scope: ast.AST) -> Iterator[tuple[str, Binding]]:
    for child in ast.iter_child_nodes(scope):
        if isinstance(child, ast.ClassDef):
            yield child.name, child
        elif isinstance(child, ast.Import | ast.ImportFrom):
            for alias in child.names:
                yield alias.asname or (alias.name.split(".")[0] if isinstance(child, ast.Import) else alias.name), (child, alias)
        elif isinstance(child, ast.Assign):
            yield from ((name.id, child.value) for name in child.targets if isinstance(name, ast.Name))
        elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name) and child.value is not None:
            yield child.target.id, child.value
        elif isinstance(child, ast.stmt | ast.ExceptHandler | ast.match_case) and not isinstance(child, _SCOPES):
            yield from _bindings(child)


def _with_aliases(name: str, texts: Iterable[str]) -> set[str]:
    """`name`, and what `as` and `=` make of it, one after another. Each text is read once."""
    aliases: dict[str, set[str]] = {}
    for text in texts:
        for before, after in _AS.findall(text):
            aliases.setdefault(before, set()).add(after)
        for after, before in _GIVEN.findall(text):
            aliases.setdefault(before, set()).add(after)
    names, waiting = {name}, [name]
    while waiting:
        new = aliases.pop(waiting.pop(), set()) - names
        names |= new
        waiting += new
    return names


class _Project:
    def __init__(self, files: Iterable[str], read: Callable[[str], str | None]):
        self.files = {path for path in files if PurePosixPath(path).suffix.lower() in PYTHON_SUFFIXES}
        self._folders = {folder.as_posix() for path in self.files for folder in PurePosixPath(path).parents}
        self._read = read
        self._roots = python_roots(lambda folder: any(path.startswith(f"{folder}/") for path in self.files))
        self._texts: dict[str, str] = {}
        self._modules: dict[str, _Module | None] = {}
        self._looked_up: dict[tuple[int, str], _Meaning | None] = {}

    def text(self, path: str) -> str:
        if path not in self._texts:
            self._texts[path] = self._read(path) or ""
        return self._texts[path]

    def module(self, path: str) -> _Module | None:
        if path not in self._modules:
            tree = parsed(self.text(path))
            self._modules[path] = _Module(path, self.text(path), tree) if tree else None
        return self._modules[path]

    def may_name(self, name: str) -> list[str]:
        """The files with a class that has bases and the name, or one the class goes by elsewhere."""
        names = _with_aliases(name, (self.text(path) for path in self.files))
        with_bases = (path for path in sorted(self.files) if _HAS_BASES.search(self.text(path)))
        return [path for path in with_bases if not names.isdisjoint(_WORD.findall(self.text(path)))]

    def is_made_from(self, found: _Class, path: str, target: ast.ClassDef) -> bool:
        means = (self._meaning(base, found.path, found.scopes, 0) for base in found.node.bases)
        return any(isinstance(each, _Class) and (each.path, each.node.lineno) == (path, target.lineno) for each in means)

    def _meaning(self, said: ast.expr, path: str, scopes: tuple[ast.AST, ...], depth: int) -> _Meaning | None:
        if isinstance(said, ast.Subscript):
            return self._meaning(said.value, path, scopes, depth)
        if isinstance(said, ast.Attribute):
            owner = self._meaning(said.value, path, scopes, depth)
            return self._member(owner, said.attr, depth) if owner else None
        if not isinstance(said, ast.Name) or depth > _DEEPEST:
            return None
        for at in range(len(scopes)):
            if found := self._named(path, scopes[at:], said.id, depth):
                return found
        return self._from_stars(path, said.id, depth)

    def _named(self, path: str, scopes: tuple[ast.AST, ...], name: str, depth: int) -> _Meaning | None:
        """What the nearest scope itself calls `name`, looked for once."""
        key = id(scopes[0]), name
        if key not in self._looked_up:
            self._looked_up[key] = None  # a name may be made from itself, and modules import each other
            found = (self._bound(each, path, scopes, depth + 1) for each in self.module(path).named(scopes[0], name))
            self._looked_up[key] = next(filter(None, found), None)
        return self._looked_up[key]

    def _bound(self, binding: Binding, path: str, scopes: tuple[ast.AST, ...], depth: int) -> _Meaning | None:
        if isinstance(binding, ast.ClassDef):
            return _Class(path, binding, scopes)
        if isinstance(binding, ast.expr):
            return self._meaning(binding, path, scopes, depth)
        node, alias = binding
        if isinstance(node, ast.Import):
            parts = alias.name.split(".")
            return self._package(parts if alias.asname else parts[:1], self._bases(path))
        owner = self._imported_from(node, path)
        return self._member(owner, alias.name, depth) if owner else None

    def _imported_from(self, node: ast.ImportFrom, path: str) -> _Package | None:
        parts = from_parts(node, folder_of(path))
        return None if parts is None else self._package(parts, [""] if node.level else self._bases(path))

    def _bases(self, path: str) -> list[str]:
        return [*self._roots, folder_of(path)]

    def _package(self, parts: list[str], bases: Iterable[str]) -> _Package | None:
        """None when the project has neither such a module nor such a folder."""
        path = try_module(parts, list(bases), self.files.__contains__) if parts else None
        is_there = path or not parts or any("/".join([*filter(None, [base]), *parts]) in self._folders for base in bases)
        return _Package(tuple(parts), path, tuple(bases)) if is_there else None

    def _member(self, owner: _Meaning, name: str, depth: int) -> _Meaning | None:
        if depth > _DEEPEST:
            return None
        if isinstance(owner, _Class):
            return self._named(owner.path, (owner.node, *owner.scopes), name, depth)
        if owner.path is not None and (found := self._of_module(owner.path, name, depth)):
            return found
        return self._package([*owner.parts, name], owner.bases)

    def _of_module(self, path: str, name: str, depth: int) -> _Meaning | None:
        module = self.module(path)
        return (self._named(path, (module.tree,), name, depth) or self._from_stars(path, name, depth)) if module else None

    def _from_stars(self, path: str, name: str, depth: int) -> _Meaning | None:
        """What `from ... import *` brings under that name."""
        key = id(self.module(path)), name
        if key not in self._looked_up:
            self._looked_up[key] = None
            stars = (self._imported_from(node, path) for node, _alias in self.module(path).named(self.module(path).tree, "*"))
            found = (self._of_module(owner.path, name, depth + 1) for owner in stars if owner and owner.path and depth < _DEEPEST)
            self._looked_up[key] = next(filter(None, found), None)
        return self._looked_up[key]
