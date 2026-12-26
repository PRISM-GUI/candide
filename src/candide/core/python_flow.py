"""Of the names of a Python function: which are still needed after some of its lines, and which surely have a value there. As a compiler
does it, on the parsed text (https://en.wikipedia.org/wiki/Live-variable_analysis). What cannot be told counts as needed, and as having
no value. No window here."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from candide.core.python_names_used import bodies_of, names_of

Set = frozenset[str]
_NONE: Set = frozenset()
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_WITH = (ast.With, ast.AsyncWith)
_TRY = (ast.Try, ast.TryStar)


def always_leaves(body: Sequence[ast.stmt]) -> bool:
    """Whether nothing goes on after it: it ends with a return or a raise, on every way."""
    last = body[-1] if body else None
    if isinstance(last, (ast.Return, ast.Raise)):
        return True
    if isinstance(last, ast.If):
        return always_leaves(last.body) and always_leaves(last.orelse)
    return False


def _reads(statement: ast.stmt) -> Set:
    """Itself, not the statements it holds, and not what it gives with `:=` before it reads it."""
    own = [each for child in ast.iter_child_nodes(statement) if not isinstance(child, ast.stmt) for each in ast.walk(child) if isinstance(each, ast.NamedExpr)]
    return names_of(statement, inside=False).read - {each.target.id for each in own if each.target.id not in names_of(each.value).read}


# What surely has a value


def flow_of(body: Sequence[ast.stmt], sure: Set = _NONE) -> tuple[Set, Set]:
    """What may be read before it was given a value there, and what surely has one at the end."""
    asked: Set = _NONE
    for statement in body:
        asked |= _reads(statement) - sure
        inner = [] if isinstance(statement, _SCOPES) else bodies_of(statement)
        asked = asked.union(*(flow_of(each, _within(statement, each, sure))[0] for each in inner))
        sure = _after(statement, sure)
    return asked, sure


def sure_before(scope: Sequence[ast.stmt], chosen: ast.stmt, sure: Set) -> Set:
    """What has a value when `chosen` begins, somewhere in `scope`."""
    for statement in scope:
        if statement is chosen:
            return sure
        for inner in [] if isinstance(statement, _SCOPES) else bodies_of(statement):
            if any(each is chosen for part in inner for each in ast.walk(part)):
                return sure_before(inner, chosen, _within(statement, inner, sure))
        sure = _after(statement, sure)
    return sure


def _within(statement: ast.stmt, inner: Sequence[ast.stmt], sure: Set) -> Set:
    """Where a list of statements that it holds begins."""
    is_body = inner is getattr(statement, "body", None)
    if isinstance(statement, _TRY):
        named = next((each.name for each in statement.handlers if each.body is inner), None)
        return flow_of(statement.body, sure)[1] if inner is statement.orelse else sure | ({named} if named else _NONE)
    if isinstance(statement, ast.Match):
        return sure | next(names_of(each, inside=False).given for each in statement.cases if each.body is inner)
    return sure | (names_of(statement, inside=False).given if is_body else _surely_given(statement))


def _after(statement: ast.stmt, sure: Set) -> Set:
    if isinstance(statement, ast.Delete):
        return sure - names_of(statement).given
    if isinstance(statement, _WITH):
        return sure | _surely_given(statement)  # it may stop an error of its body, as contextlib.suppress does
    if isinstance(statement, ast.If):
        ways = [flow_of(each, _within(statement, each, sure))[1] for each in (statement.body, statement.orelse) if each and not always_leaves(each)]
        return _of_all([*ways, *([] if statement.orelse else [sure | _surely_given(statement)])], sure)
    if isinstance(statement, _TRY):
        ways = [flow_of([*statement.body, *statement.orelse], sure)[1]] if not always_leaves([*statement.body, *statement.orelse]) else []
        ways += [flow_of(each.body, sure)[1] for each in statement.handlers if not always_leaves(each.body)]
        return flow_of(statement.finalbody, _of_all(ways, sure))[1]
    if isinstance(statement, ast.While):
        return sure | _surely_given(statement)
    if isinstance(statement, (*_LOOPS, ast.Match)):
        return sure
    return sure | _surely_given(statement)


def _of_all(ways: list[Set], otherwise: Set) -> Set:
    return frozenset.intersection(*ways) if ways else otherwise


def _surely_given(statement: ast.stmt) -> Set:
    """Without those that a `:=` gives on some ways only."""
    maybe = _NONE
    for node in ast.walk(statement):
        if isinstance(node, (ast.BoolOp, ast.IfExp, ast.comprehension)):
            maybe |= {each.target.id for each in ast.walk(node) if isinstance(each, ast.NamedExpr)}
    return names_of(statement, inside=False).given - maybe


# What is still needed


@dataclass(frozen=True)
class _Ways:
    """What is needed where each way out leads."""

    error: Set
    leaves: Set = _NONE  # a return
    breaks: Set = _NONE
    goes_on: Set = _NONE  # a continue


@dataclass
class _Needed:
    chosen: ast.stmt
    found: Set = field(default=_NONE)

    def before(self, body: Sequence[ast.stmt], needed: Set, ways: _Ways) -> Set:
        for statement in reversed(body):
            needed |= ways.error
            if statement is self.chosen:
                self.found |= needed
            needed = self._through(statement, needed, ways)
        return needed | ways.error

    def _through(self, statement: ast.stmt, after: Set, ways: _Ways) -> Set:
        read = _reads(statement)
        match statement:
            case ast.Return():
                return read | ways.leaves
            case ast.Raise():
                return read | ways.error
            case ast.Break():
                return ways.breaks
            case ast.Continue():
                return ways.goes_on
            case ast.If():
                return read | self.before(statement.body, after, ways) | self.before(statement.orelse, after, ways)
            case ast.For() | ast.AsyncFor() | ast.While():
                return read | self._around(statement, after, ways, names_of(statement, inside=False).given)
            case ast.With() | ast.AsyncWith():
                return read | (self.before(statement.body, after, replace(ways, error=ways.error | after)) - _surely_given(statement))
            case ast.Try() | ast.TryStar():
                return self._try(statement, after, ways)
            case ast.Match():
                return read | after.union(*(self.before(case.body, after, ways) - names_of(case, inside=False).given for case in statement.cases))
        return (after - _surely_given(statement)) | read

    def _around(self, loop, after: Set, ways: _Ways, given: Set) -> Set:
        ends = self.before(loop.orelse, after, ways)
        needed = ends
        while True:  # it only grows, and there are so many names
            turn = self.before(loop.body, needed, replace(ways, breaks=after, goes_on=needed))
            more = needed | (turn - given if isinstance(loop, (ast.For, ast.AsyncFor)) else turn | _reads(loop))
            if more == needed:
                return needed
            needed = more

    def _try(self, statement, after: Set, ways: _Ways) -> Set:
        last = self.before(statement.finalbody, after | ways.leaves | ways.breaks | ways.goes_on if statement.finalbody else after, ways)
        inside = replace(ways, error=ways.error | last)
        if statement.finalbody:
            inside = _Ways(inside.error, last, last, last)
        caught = frozenset().union(*(names_of(each, inside=False).read | (self.before(each.body, last, inside) - {each.name}) for each in statement.handlers))
        tried = replace(inside, error=inside.error | caught)
        return self.before(statement.body, self.before(statement.orelse, last, inside), tried)


def needed_after(scope: Sequence[ast.stmt], chosen: ast.stmt, always: Set) -> Set:
    """What may be read once `chosen` has run, before it is given another value. `always`: what others may read at any time."""
    looking = _Needed(chosen)
    looking.before(scope, _NONE, _Ways(always, leaves=always))
    return looking.found
