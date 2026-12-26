"""Where a source uses another one of the project: the line that imports it, then each line that names something of it.
Pure. By name, as the text reads: no compiler is asked."""

from __future__ import annotations

import ast
import functools
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from candide.core.imports import PYTHON_SUFFIXES, _without_comments, folder_of, from_parts, parsed


class Place(NamedTuple):
    line: int  # 0-based
    byte: int  # UTF-8 offset in the line
    name: str = ""  # what is named there; "" for the line that imports


class Use(NamedTuple):
    path: str
    line: int
    byte: int
    name: str
    text: str  # the line
    target: str


def places(path: str, text: str, target: str, target_text: str, imported_at: list[int]) -> list[Place]:
    """One per line. `imported_at`: the lines of `path` that import or include `target`."""
    named = _in_python(path, text, target) if path.endswith(tuple(PYTHON_SUFFIXES)) else _in_cpp(text, target_text)
    first = {line: Place(line, 0) for line in imported_at}
    for place in sorted(named, key=lambda place: (place.line, place.byte, not place.name)):
        first.setdefault(place.line, place)
    return sorted(first.values())


def most_named(uses: Iterable[Use], how_many: int) -> list[tuple[str, int]]:
    """What is named the most, and in how many lines."""
    return Counter(use.name for use in uses if use.name).most_common(how_many)


# Python


def _in_python(path: str, text: str, target: str) -> Iterator[Place]:
    """simplify: a local name that hides an imported one counts as a use of it; upgrade path: the scopes of `symtable`."""
    imports, chains = _read_python(text)
    modules, things = _bound(imports, folder_of(path), _dotted_path(target))
    for chain, line, byte in chains:
        if chain in things:
            yield Place(line, byte, chain)
        elif chain.rpartition(".")[0] in modules:
            yield Place(line, byte, chain.rpartition(".")[2])
        elif chain in modules:
            yield Place(line, byte)


@functools.lru_cache(8)  # a file is asked about once for each module it uses
def _read_python(text: str) -> tuple[list[ast.Import | ast.ImportFrom], list[tuple[str, int, int]]]:
    """Its imports, and each `a.b.c` in it with its place, a longer one before those it holds."""
    tree = parsed(text)
    nodes = list(ast.walk(tree)) if tree is not None else []
    chains = [(_chain(node), node.lineno - 1, node.col_offset) for node in nodes if isinstance(node, ast.Name | ast.Attribute)]
    return [node for node in nodes if isinstance(node, ast.Import | ast.ImportFrom)], [each for each in chains if each[0]]


def _bound(imports: list[ast.Import | ast.ImportFrom], folder: str, module: str) -> tuple[set[str], set[str]]:
    """The names that stand for `module`, and those that stand for something of it."""
    modules, things = set(), set()
    for node in imports:
        if isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names if _is(alias.name, module)}
        elif (parts := from_parts(node, folder)) is not None:
            for alias in node.names:
                if _is(".".join([*parts, alias.name]), module):
                    modules.add(alias.asname or alias.name)
                elif _is(".".join(parts), module):
                    things.add(alias.asname or alias.name)
    return modules, things


def _dotted_path(path: str) -> str:
    return path.rpartition(".")[0].removesuffix("/__init__").replace("/", ".")


def _is(name: str, module: str) -> bool:
    """Whether `candide.core` names `src.candide.core`."""
    return bool(name) and f".{module}".endswith(f".{name}")


def _chain(node: ast.expr) -> str:
    """`a.b.c` as it is written; "" for what is not only names."""
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(names)]) if isinstance(node, ast.Name) else ""


# C and C++

_WORD = re.compile(r"[^\W\d]\w*")
_STRINGS = re.compile(r'"(?:\\.|[^"\\\n])*"')
_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)", re.MULTILINE)
_DIRECTIVE = re.compile(r"^[ \t]*#(?:\\\n|[^\n])*", re.MULTILINE)
_OPEN_ALL = re.compile(r'\b(?:namespace\b[\w:\s]*|extern\s*"[^"]*"\s*)$')  # its braces hold declarations as the file does
_TYPE = re.compile(r"\b(?:class|struct|union|enum(?:\s+(?:class|struct))?|concept)\s+(?:\[\[[^\]]*\]\]\s*|[A-Z][A-Z0-9_]+\s+)*(\w+)")
_ENUM = re.compile(r"\benum\s+(?!class\b|struct\b)")
_USING = re.compile(r"\busing\s+(\w+)\s*=")
_CALLED = re.compile(r"(~?\w+)\s*\(")
_NOT_NAMES = frozenset({"alignas", "decltype", "explicit", "noexcept", "requires", "operator", "defined", "sizeof", "__attribute__", "static_assert", "if", "for", "while"})


def _in_cpp(text: str, target_text: str) -> Iterator[Place]:
    names = declared(target_text)
    for row, code in enumerate(_read_cpp(text)):
        if found := next((word for word in _WORD.finditer(code) if word[0] in names), None):
            yield Place(row, len(code[: found.start()].encode()), found[0])


@functools.lru_cache(8)
def _read_cpp(text: str) -> list[str]:
    """Its lines, without comments, strings and includes."""
    return [
        "" if line.lstrip().startswith("#include") else _STRINGS.sub(lambda said: " " * len(said[0]), line)
        for line in _without_comments(text).split("\n")
    ]


@functools.lru_cache(512)
def declared(text: str) -> frozenset[str]:
    """What a header offers to those that include it: its macros, types, functions and variables, not the members."""
    code = _without_comments(text)
    names = set(_DEFINE.findall(code))
    for head, body in _declarations(_DIRECTIVE.sub("", code)):
        names.update(_named_by(head))
        if _ENUM.search(head):
            names.update(part.split("=")[0].strip() for part in body.split(","))
    return frozenset(name for name in names if _WORD.fullmatch(name)) - _NOT_NAMES


def _declarations(code: str) -> Iterator[tuple[str, str]]:
    """Each declaration that is in no other but a namespace, as what comes before its "{" or ";", and what its braces hold."""
    start = at = 0
    while (at := _next(code, at, "{;}")) < len(code):
        head = code[start:at]
        if code[at] == "{" and not _OPEN_ALL.search(head):
            end = _closing(code, at)
            yield head, code[at + 1 : end]
            at = end
        elif code[at] == ";":
            yield head, ""
        at += 1
        start = at


def _next(code: str, at: int, marks: str) -> int:
    return min((place for mark in marks if (place := code.find(mark, at)) >= 0), default=len(code))


def _closing(code: str, at: int) -> int:
    depth = 0
    for brace in re.compile(r"[{}]").finditer(code, at):
        depth += 1 if brace[0] == "{" else -1
        if depth == 0:
            return brace.start()
    return len(code)


def _named_by(head: str) -> Iterator[str]:
    if found := _USING.search(head) or _TYPE.search(head):
        yield found[1]
    elif called := next((each for each in _CALLED.finditer(head) if each[1] not in _NOT_NAMES), None):
        yield called[1]
    elif words := _WORD.findall(head.split("=")[0]):  # a variable; `using namespace x` and a closing brace name nothing new
        yield from words[-1:] if len(words) > 1 and words[0] != "using" else ()
