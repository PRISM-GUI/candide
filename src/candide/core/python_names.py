"""Python modules named elsewhere than in imports, once a file or a folder has another name: in strings
(`mock.patch("pkg.a.f")`), the entry points, the tools' modules and the paths of a pyproject.toml, a setup.cfg or a
setup.py, the commands of CI files, and Markdown pages."""

from __future__ import annotations

import ast
import functools
import itertools
import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import PurePosixPath

from candide.core.code_model import TextEdit
from candide.core.file_moves import moved
from candide.core.imports import PYTHON_SUFFIXES, folder_of, parsed
from candide.core.location import Position, Range
from candide.core.python_moves import Left, Modules, names_of, utf16

_LONGEST = 500  # letters of a name, or of an import read for its names
_DOTTED = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::[\w.]+)?")
_CONFIGURATIONS = {
    "pyproject.toml": re.compile(r"""(?P<quote>["'])(?P<name>[^"'\n]+)(?P=quote)"""),
    "setup.cfg": re.compile(r"=[ \t]*(?P<name>[\w.]+:[\w.]+)"),
    "setup.py": re.compile(r"""["'][\w.-]{1,100}[ \t]{0,9}=[ \t]{0,9}(?P<name>[\w.]+:[\w.]+)"""),
}
_CI = re.compile(r"(?:^|/)(?:\.github/(?:workflows|actions)/.+\.ya?ml|\.circleci/.+\.ya?ml|(?:\.gitlab-ci|azure-pipelines|\.travis)\.ya?ml|tox\.ini)$")
_PAGE = re.compile(r"\.(?:md|markdown)$", re.IGNORECASE)
_HISTORY = re.compile(r"(?:^|/)(?:change|history|news|release)[^/]*$", re.IGNORECASE)  # what it was called then
# `python -m a`, a path of two parts or more or that ends with .py, `pkg.a.f`, `pkg.a:f`
_IN_WORDS = re.compile(
    r"""(?<![\w./:@-])(?:-m[ \t]++(?P<module>[\w.]++)(?![/\w-])|(?P<path>(?:[\w.-]++/)++[\w.-]*+|\w[\w-]*+\.pyi?(?![\w.:/-]))"""
    r"""|(?P<name>[^\W\d]\w*+(?:\.[^\W\d]\w*+)++(?::[^\W\d][\w.]*+)?)(?![\w/-]))"""
)
_IMPORTED = re.compile(r"\bfrom[ \t]++([\w.]++)[ \t]++import[ \t]++([^\n`]++)")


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
        find = _finder(path, names)
        text = read(path) if find else None
        if text is None or not named.search(text):
            continue
        for place, before, after in find(text):
            if after is None:
                left.append(path)
            elif after != before:
                edits.append(TextEdit(path, place, after))
    return edits, list(dict.fromkeys(left))


Found = Iterator[tuple[Range, str, str | None]]  # a name, and what it becomes: None when only the user can tell


def _finder(path: str, names: _Names) -> Callable[[str], Found] | None:
    folder = folder_of(path)
    if configuration := _CONFIGURATIONS.get(PurePosixPath(path).name):
        def configured(text: str) -> Found:
            found = _configured(configuration, text)
            strings = [(place, name, names.now(name)) for place, name in _strings(text)] if _is_python(path) else []
            return itertools.chain(strings, ((place, name, names.configured(name, folder)) for place, name in found))

        return configured
    if _is_python(path):
        return lambda text: ((place, name, names.now(name)) for place, name in _strings(text))
    if _CI.search(path):
        return lambda text: _in_words(text, names, "", skipped="#")
    if _PAGE.search(path) and not _HISTORY.search(path):
        return lambda text: _in_words(text, names, folder)
    return None


def _in_words(text: str, names: _Names, folder: str, skipped: str = "\0") -> Found:
    """The names among other words. Lines that start with `skipped` are comments."""
    for number, line in enumerate(text.split("\n")):
        if line.lstrip().startswith(skipped):
            continue
        for match in _IN_WORDS.finditer(line):
            kind = match.lastgroup
            said = match[kind].rstrip(".")
            after = names.path(said, folder) if kind == "path" else names.now(said, is_module=kind == "module")
            yield _span(number, line[: match.start(kind)], said), said, after
        for match in _IMPORTED.finditer(line):
            if any(names.goes(f"{match[1]}.{name}") for name in re.findall(r"\w+", match[2][:_LONGEST])):
                yield _span(number, "", ""), match[0], None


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

    def path(self, name: str, folder: str) -> str:
        """From the file's folder, or from the project's own when it has several parts."""
        for base in dict.fromkeys([folder, ""] if "/" in name else [folder]):
            whole = posixpath.normpath(posixpath.join(base, name))
            if after := moved(whole, self._modules.old, self._modules.new):
                return posixpath.relpath(after, base or ".") + ("/" if name.endswith("/") else "")
        return name

    def goes(self, name: str) -> bool:
        """Whether `name` is a module that moved."""
        found = self._modules.find(name.split("."), self._modules.roots)
        return found is not None and self._modules.goes(found[1])

    def now(self, name: str, is_module: bool = False) -> str | None:
        """What `name` becomes: itself when it stays, None when it may name what moved and only the user can tell."""
        if len(name) > _LONGEST or not _DOTTED.fullmatch(name):
            return name
        module, colon, inside = name.partition(":")
        parts = module.split(".")
        found = self._modules.longest(parts, self._modules.roots)
        if found is None or (len(parts) == 1 and not colon and not is_module):  # one word can be anything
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
