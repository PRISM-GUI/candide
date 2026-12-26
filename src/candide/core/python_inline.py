"""A variable of Python that goes away: its value is written where it was read. What to change, or why it cannot be. No window here."""

from __future__ import annotations

import ast
from collections.abc import Iterator, Sequence

from candide.core.python_names_used import arguments_of, bodies_of, names_of, own_statements, read_when_run
from candide.core.python_source import CannotChange, Change, Place, Source, span_of

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_WORKS = (ast.Call, ast.Await, ast.List, ast.Dict, ast.Set, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)  # another one each time
_LOOKS = (*_WORKS, ast.Attribute, ast.Subscript)  # it depends on what is there at that time


def inline_variable(text: str, at: Place) -> Change:
    source = Source(text)
    path = _name_at(source.tree, at)
    name = path[-1].id
    scope = _scope_of(name, path)
    body, given = _given_at(name, scope)
    value = given.value
    following = body[body.index(given) + 1 :]
    uses = [use for statement in following for use in _uses(name, statement)]
    _check_uses(name, scope, given, uses)
    last = max(index for index, statement in enumerate(following) if _uses(name, statement))
    _check_steady(names_of(value).read, following[: last + 1])
    line, indent = span_of(given)[0]
    end = span_of(given)[1]
    rest = source.lines[end[0]][end[1] :].strip()
    if source.lines[line][:indent].strip() or rest and not rest.startswith(b"#"):
        raise CannotChange(f"{name} does not get its value on a line of its own")

    written = source.between(*span_of(value))
    if any(isinstance(each, ast.JoinedStr) for use in uses for each in use[:-1]) and any(letter in written for letter in "'\"\\\n{"):
        raise CannotChange("The value cannot be written inside an f-string")
    edits = [(*span_of(use[-1]), _fitting(use, value, written)) for use in uses]
    row, byte = span_of(uses[0][-1])[0]
    comment_at = end[1] + len(source.lines[end[0]][end[1] :]) - len(source.lines[end[0]][end[1] :].lstrip())
    gone = ((line, indent), (end[0], comment_at), "") if rest else ((line, 0), (end[0] + 1, 0), "")
    removed = end[0] - line + (0 if rest else 1)
    return Change([gone, *edits], "", [(row - removed, byte)], _note(name, value, uses, following))


def _name_at(node: ast.AST, at: Place) -> list[ast.AST]:
    if (path := _down_to(node, at)) is None:
        raise CannotChange("Put the caret on the name of a variable")
    return path


def _down_to(node: ast.AST, at: Place) -> list[ast.AST] | None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.Name, ast.arg)) and span_of(child)[0] <= at <= span_of(child)[1]:
            if isinstance(child, ast.arg):
                raise CannotChange(f"{child.arg} is a parameter: its value comes from the calls")
            return [node, child]
        if (below := _down_to(child, at)) is not None:
            return [node, *below]
    return None


def _scope_of(name: str, path: Sequence[ast.AST]) -> ast.AST:
    """The function, or the file, whose variable it is."""
    for node in reversed(path[:-1]):
        if isinstance(node, _FUNCTIONS) and name in arguments_of(node):
            raise CannotChange(f"{name} is a parameter: its value comes from the calls")
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Module)):
            statements = list(own_statements(node.body))
            if any(isinstance(each, (ast.Global, ast.Nonlocal)) and name in each.names for each in statements):
                raise CannotChange(f"{name} is a global or nonlocal name")
            if any(name in names_of(each, inside=False).given for each in statements):
                if isinstance(node, ast.ClassDef):
                    raise CannotChange(f"{name} is an attribute of the class")
                return node
    raise CannotChange(f"{name} does not get its value in this file")


def _given_at(name: str, scope: ast.AST) -> tuple[list[ast.stmt], ast.Assign | ast.AnnAssign]:
    """The one statement that gives its value, and the list it is in."""
    found = [(body, each) for body in _lists_of(scope.body) for each in body if name in names_of(each, inside=False).given]
    if len(found) > 1:
        raise CannotChange(f"{name} gets a value in more than one place")
    body, given = found[0]
    target = given.targets[0] if isinstance(given, ast.Assign) and len(given.targets) == 1 else getattr(given, "target", None)
    if not isinstance(given, (ast.Assign, ast.AnnAssign)) or given.value is None or not isinstance(target, ast.Name) or target.id != name:
        raise CannotChange(f"{name} does not get its value from a plain {name} = …")
    if any(isinstance(each, (ast.Yield, ast.YieldFrom, ast.NamedExpr)) for each in ast.walk(given.value)):
        raise CannotChange("Its value does more than to give a value")
    return body, given


def _lists_of(body: list[ast.stmt]) -> Iterator[list[ast.stmt]]:
    yield body
    for statement in body:
        if not isinstance(statement, (*_FUNCTIONS, ast.ClassDef)):
            for inner in bodies_of(statement):
                yield from _lists_of(inner)


def _uses(name: str, node: ast.AST) -> list[list[ast.AST]]:
    """The way down to each place that reads it."""
    if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load):
        return [[node]]
    if isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Lambda)):
        if name in read_when_run(node):
            raise CannotChange(f"A function reads {name} later, when its value may be another")
        return [[node, *below] for child in _outside_of_body(node) for below in _uses(name, child)]
    if isinstance(node, _COMPREHENSIONS) and any(name in names_of(each.target).given for each in node.generators):
        if name in names_of(node).read:
            raise CannotChange(f"{name} is two variables in one line")
        return []
    return [[node, *below] for child in ast.iter_child_nodes(node) for below in _uses(name, child)]


def _outside_of_body(node: ast.AST) -> list[ast.AST]:
    body = [node.body] if isinstance(node, ast.Lambda) else node.body
    return [child for child in ast.iter_child_nodes(node) if child not in body]


def _check_uses(name: str, scope: ast.AST, given: ast.stmt, uses: Sequence[list[ast.AST]]) -> None:
    everywhere = [use for statement in scope.body for use in _uses(name, statement)]
    if not everywhere:
        raise CannotChange(f"{name} is never read")
    if len(everywhere) > len(uses):
        raise CannotChange(f"{name} is read where it did not get this value on every way")
    read = names_of(given.value).read
    for use in uses:
        for node in use:
            if isinstance(node, _COMPREHENSIONS) and (hidden := read & frozenset().union(*(names_of(each.target).given for each in node.generators))):
                raise CannotChange(f"{min(hidden)} is another variable where {name} is read")


def _check_steady(read: frozenset[str], statements: Sequence[ast.stmt]) -> None:
    """What the value is made of must be the same at the places it goes to."""
    *before, last = statements
    changed = frozenset().union(*(names_of(each).given for each in before))
    if bodies_of(last) or not isinstance(last, (ast.Assign, ast.AnnAssign, ast.AugAssign)):  # those give theirs once all is read
        changed |= names_of(last).given
    if together := read & changed:
        raise CannotChange(f"{min(together)} changes before the last place that reads it")


def _fitting(use: Sequence[ast.AST], value: ast.expr, written: str) -> str:
    """With brackets when without them it would be read as something else."""
    inside = use[len(use) - 2]
    is_an_argument = isinstance(inside, (ast.keyword, ast.Call))
    if isinstance(value, ast.Tuple) and written.startswith("(") and written.endswith(")"):
        return written
    if "\n" in written and not is_an_argument or isinstance(inside, ast.Attribute) and isinstance(value, ast.Constant):
        return f"({written})"
    start = next(at for at in range(len(use) - 1, -1, -1) if at == 0 or not isinstance(use[at - 1], ast.expr))
    if start == len(use) - 1:  # it is there alone
        alone = isinstance(inside, (ast.Assign, ast.Return, ast.For, ast.AsyncFor)) or not isinstance(value, ast.Tuple)
        return written if alone and not (isinstance(inside, ast.comprehension) and isinstance(value, (ast.IfExp, ast.Lambda))) else f"({written})"
    return written if _reads_the_same(use[start], use[-1], written) else f"({written})"


def _reads_the_same(around: ast.expr, use: ast.Name, written: str) -> bool:
    """Both ways are written, then read again: once with brackets, once without."""
    mark = "it_goes_here_"
    kept, use.id = use.id, mark
    try:
        text = ast.unparse(around)
    finally:
        use.id = kept
    try:
        with_none, with_some = (ast.dump(ast.parse(text.replace(mark, form), mode="eval")) for form in (written, f"({written})"))
    except SyntaxError:
        return False
    return with_none == with_some


def _note(name: str, value: ast.expr, uses: Sequence[list[ast.AST]], following: Sequence[ast.stmt]) -> str:
    works, looks = (any(isinstance(each, kinds) for each in ast.walk(value)) for kinds in (_WORKS, _LOOKS))
    last = max(index for index, statement in enumerate(following) if _uses(name, statement))
    if not works:
        return "What it reads may have changed before the last place" if looks and any(map(_may_change, following[:last])) else ""
    if len(uses) > 1:
        return f"What {name} was is now computed {len(uses)} times"
    loops = (ast.For, ast.AsyncFor, ast.While, ast.comprehension, *_COMPREHENSIONS)
    if any(isinstance(node, loops) for node in uses[0]):
        return f"What {name} was may now be computed many times"
    return f"What {name} was is now computed later" if last else ""


def _may_change(statement: ast.stmt) -> bool:
    return any(isinstance(each, (ast.Call, ast.Await)) or isinstance(getattr(each, "ctx", None), (ast.Store, ast.Del)) and isinstance(each, (ast.Attribute, ast.Subscript)) for each in ast.walk(statement))
