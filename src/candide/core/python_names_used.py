"""Which names Python code reads, and which it gives a value. No window here."""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator, Sequence
from typing import NamedTuple

Function = ast.FunctionDef | ast.AsyncFunctionDef
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class Names(NamedTuple):
    read: frozenset[str]
    given: frozenset[str]


def names_of(node: ast.AST, *, inside: bool = True) -> Names:
    """What it reads and gives in its own scope: of a function in it, what comes from outside. `inside`: with the statements it holds."""
    found = _Names(inside)
    found.visit(node)
    return Names(frozenset(found.read), frozenset(found.given))


class _Names(ast.NodeVisitor):
    def __init__(self, inside: bool):
        self.read: set[str] = set()
        self.given: set[str] = set()
        self._inside = inside

    def generic_visit(self, node):
        for child in ast.iter_child_nodes(node):
            if self._inside or not isinstance(child, ast.stmt):
                self.visit(child)

    def visit_Name(self, node):
        (self.read if isinstance(node.ctx, ast.Load) else self.given).add(node.id)

    def visit_AugAssign(self, node):
        if isinstance(node.target, ast.Name):
            self.read.add(node.target.id)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self.given.add(node.name)
        self._function(node, node.body, [*node.decorator_list, *([node.returns] if node.returns else [])])

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        self._function(node, [node.body], [])

    def _function(self, node, body: Sequence[ast.AST], around: Iterable[ast.AST]) -> None:
        for each in (*around, *node.args.defaults, *(value for value in node.args.kw_defaults if value), *(arg.annotation for arg in _args(node.args) if arg.annotation)):
            self.visit(each)
        self._scope(body, {arg.arg for arg in _args(node.args)})

    def _scope(self, body: Iterable[ast.AST], given: set[str]) -> None:
        found = [names_of(each) for each in body]
        nonlocals = {name for each in body for part in ast.walk(each) if isinstance(part, ast.Nonlocal) for name in part.names}
        given = given.union(*(each.given for each in found)) - nonlocals
        self.read |= frozenset().union(*(each.read for each in found)) - given | nonlocals

    def visit_ClassDef(self, node):
        self.given.add(node.name)
        for each in (*node.decorator_list, *node.bases, *node.keywords):
            self.visit(each)
        self._scope(node.body, set())

    def _comprehension(self, node):
        self._scope(ast.iter_child_nodes(node), set())

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comprehension

    def visit_alias(self, node):
        self.given.add(node.asname or node.name.partition(".")[0])

    def visit_ExceptHandler(self, node):
        if node.name:
            self.given.add(node.name)
        self.generic_visit(node)

    def _captured(self, node):
        name = node.rest if isinstance(node, ast.MatchMapping) else node.name
        if name:
            self.given.add(name)
        self.generic_visit(node)

    visit_MatchAs = visit_MatchStar = visit_MatchMapping = _captured


def _args(args: ast.arguments) -> list[ast.arg]:
    return [*args.posonlyargs, *args.args, *([args.vararg] if args.vararg else []), *args.kwonlyargs, *([args.kwarg] if args.kwarg else [])]


def arguments_of(function: Function) -> list[str]:
    return [arg.arg for arg in _args(function.args)]


def read_when_run(node: Function | ast.ClassDef | ast.Lambda) -> frozenset[str]:
    """What its body takes from outside, without its decorators and defaults, which are read where it is written."""
    found = _Names(True)
    found._scope([node.body] if isinstance(node, ast.Lambda) else node.body, set() if isinstance(node, ast.ClassDef) else {arg.arg for arg in _args(node.args)})
    return frozenset(found.read)


def bodies_of(statement: ast.stmt) -> list[list[ast.stmt]]:
    """The lists of statements it holds."""
    holders = [statement, *getattr(statement, "handlers", []), *getattr(statement, "cases", [])]
    return [body for holder in holders for field in ("body", "orelse", "finalbody") if (body := getattr(holder, field, None))]


def own_statements(body: Iterable[ast.stmt]) -> Iterator[ast.stmt]:
    """Those of the scope, at any depth: not what a function or a class in it holds."""
    for statement in body:
        yield statement
        if not isinstance(statement, (*_FUNCTIONS, ast.ClassDef)):
            for inner in bodies_of(statement):
                yield from own_statements(inner)


def own_expressions(body: Iterable[ast.stmt], kinds: tuple[type, ...]) -> bool:
    """Whether the scope has one of these in it, a function or a lambda inside not looked at."""
    waiting: list[ast.AST] = list(body)
    while waiting:
        node = waiting.pop()
        if isinstance(node, kinds):
            return True
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Lambda)):
            waiting += ast.iter_child_nodes(node)
    return False
