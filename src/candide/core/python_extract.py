"""An expression of Python that becomes a variable, or statements that become a function: what to change in the file, or why it cannot be.
The Python language servers do not do it. No window here.

simplify: read from this file alone, by Python's own parser: a file with a mistake in it is refused, and a name another module takes from
this one is not known when lines of the module itself become a function."""

from __future__ import annotations

import ast
import builtins
import itertools
import keyword
import re
from collections.abc import Sequence
from typing import NamedTuple

from candide.core.python_flow import always_leaves, flow_of, needed_after, sure_before
from candide.core.python_names_used import Function, arguments_of, bodies_of, names_of, own_expressions, own_statements

Place = tuple[int, int]  # the line and the byte in it, from 0
Edit = tuple[Place, Place, str]

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_NO_VALUE = (ast.Starred, ast.Slice, ast.FormattedValue, ast.NamedExpr, ast.GeneratorExp, ast.Yield, ast.YieldFrom)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_VERB = re.compile(r"^(?:get|make|read|load|compute|calc|find|build|create)_(?=[a-z])")
_KNOWN = {"len": "length", "sum": "total"}
_WHOLE = "Select an expression that is whole"
_WHOLE_LINES = "Select whole statements, one after another"


class CannotExtract(ValueError):
    """And why."""


class Extracted(NamedTuple):
    edits: list[Edit]  # in the text as it was, none over another
    name: str
    places: list[Place]  # where the name is afterwards; it is made at the first
    note: str = ""  # what is not as before

    @property
    def name_at(self) -> Place:
        return self.places[0]

    def applied(self, text: str) -> str:
        lines = text.encode().split(b"\n")
        starts = [0, *itertools.accumulate(len(line) + 1 for line in lines)]
        data = text.encode()
        for (first, begin), (last, end), new in sorted(self.edits, reverse=True):
            data = data[: starts[first] + begin] + new.encode() + data[starts[last] + end :]
        return data.decode()


# A variable


def extract_variable(text: str, begin: Place, end: Place) -> Extracted:
    source = _Source(text)
    begin, end = source.trimmed(begin, end)
    path, outer = _expression(source, begin, end)
    chosen, statement = path[-1], next(node for node in reversed(path) if isinstance(node, ast.stmt))
    if _is_text(statement):
        raise CannotExtract("This text is the documentation")
    if isinstance(chosen, _NO_VALUE) or not isinstance(getattr(chosen, "ctx", ast.Load()), ast.Load) or isinstance(path[-2], ast.JoinedStr):
        raise CannotExtract(_WHOLE)
    _check_time(source, path, statement)
    note = "It is read now even when the line would not have needed it" if _is_sometimes_read(path) else ""
    line, indent = source.start_of(statement)
    if source.lines[line][:indent].strip():
        raise CannotExtract("The statement is not on a line of its own")
    name = _new_name(_said_by(chosen), source.tree)
    margin = source.lines[line][:indent].decode()
    value = source.between(*_span(chosen))
    if not _is_one_expression(value):
        value = f"({value})"
    if isinstance(statement, ast.Expr) and statement.value is chosen:
        return Extracted([(outer[0], outer[1], f"{name} = {value}")], name, [(line, indent)])
    given = f"{name} = {value}\n{margin}"
    row, byte = outer[0]
    return Extracted([((line, indent), (line, indent), given), (*outer, name)], name, [(line, indent), (row + given.count("\n"), byte)], note)


def _expression(source: _Source, begin: Place, end: Place) -> tuple[list[ast.AST], tuple[Place, Place]]:
    """The way down to the expression that is there, and what stands for it: with the brackets that were chosen around it."""
    outer = begin, end
    while begin < end:
        if (path := _path_to(source.tree, begin, end)) is not None:
            return path, outer
        inside = source.between(begin, end)
        if not (inside.startswith("(") and inside.endswith(")")):
            break
        begin, end = source.trimmed((begin[0], begin[1] + 1), (end[0], end[1] - 1))
    raise CannotExtract(_WHOLE)


def _path_to(node: ast.AST, begin: Place, end: Place) -> list[ast.AST] | None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.expr) and _span(child) == (begin, end):
            return [node, child]
        if (below := _path_to(child, begin, end)) is not None:
            return [node, *below]
    return None


def _check_time(source: _Source, path: Sequence[ast.AST], statement: ast.stmt) -> None:
    """Above the statement it has to give the same."""
    read = names_of(path[-1]).read
    if isinstance(statement, ast.While):
        raise CannotExtract("A while reads it again at each turn")
    if source.is_elif(statement):
        raise CannotExtract("Nothing can be written above an elif")
    if any(isinstance(node, ast.Lambda) for node in path):
        raise CannotExtract("It is read when the lambda is called, not above it")
    if any(isinstance(node, ast.ClassDef) for node in path[: path.index(statement)][-1:]):
        raise CannotExtract("The class would have one more attribute")
    if any(below in (getattr(node, "annotation", None), getattr(node, "returns", None)) for node, below in zip(path, path[1:])):
        raise CannotExtract("A type stays where it is")
    if any(isinstance(node, ast.match_case) for node in path):
        raise CannotExtract("It is read when the case is met, not above it")
    for node in path:
        if isinstance(node, _COMPREHENSIONS) and node.generators[0].iter not in path:  # that one is read once, before the others
            _refuse_given(frozenset().union(*(names_of(each.target).given for each in node.generators)) & read)
    _refuse_given({each.target.id for each in ast.walk(statement) if isinstance(each, ast.NamedExpr)} & read)
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        _refuse_given(names_of(statement, inside=False).given & read)


def _is_sometimes_read(path: Sequence[ast.AST]) -> bool:
    """`b` of `a and b`, or of `b if a else c`: it may fail where it was not read before."""
    if isinstance(path[-1], (ast.Name, ast.Constant)):
        return False
    pairs = list(zip(path, path[1:]))
    return any(
        (isinstance(node, ast.BoolOp) and below is not node.values[0])
        or (isinstance(node, ast.IfExp) and below is not node.test)
        or (isinstance(node, _COMPREHENSIONS) and below is not node.generators[0])
        or (isinstance(node, ast.comprehension) and below is not node.iter)
        for node, below in pairs
    )


def _refuse_given(names: frozenset[str] | set[str]) -> None:
    if names:
        raise CannotExtract(f"{min(names)} has its value further in that line only")


def _is_one_expression(value: str) -> bool:
    try:
        return len(ast.parse(f"value = {value}").body) == 1
    except SyntaxError:
        return False


def _said_by(node: ast.AST) -> str:
    called = isinstance(node, ast.Call)
    node = node.func if called else node
    word = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) and called else ""
    if called and isinstance(node, ast.Name) and not _VERB.match(word):
        return _KNOWN.get(word, "value")
    said = _VERB.sub("", word.strip("_").lower())
    return said if said.isidentifier() else "value"


def _new_name(wished: str, tree: ast.AST) -> str:
    taken = {*keyword.kwlist, *dir(builtins)}
    for node in ast.walk(tree):
        taken |= {getattr(node, field, None) for field in ("id", "arg", "asname")} | ({node.name} if isinstance(getattr(node, "name", None), str) else set())
    return next(name for number in range(1, len(taken) + 3) if (name := wished if number == 1 else f"{wished}_{number}") not in taken)


# A function


def extract_function(text: str, begin: Place, end: Place) -> Extracted:
    source = _Source(text)
    begin, end = source.trimmed(begin, end)
    around, chosen = _statements(source, begin, end)
    scope = next(node for node in reversed(around) if isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Module)))
    first, last = _region(source, chosen, begin, end)
    returns = _check_moves(chosen, scope)
    taken, given = _exchanged(around, scope, chosen, returns)
    owner = _owner(around, scope, taken | names_of_all(chosen))
    if owner is None and own_expressions(chosen, (ast.Call,)) and "super" in names_of_all(chosen):
        raise CannotExtract("super() needs the method it is in")
    name = _new_name("extracted", source.tree)
    order = _order(around, scope)
    takes = sorted(taken - {owner}, key=lambda each: order.get(each, len(order)))
    gives = sorted(given, key=lambda each: _first_given(chosen, each))
    waits = own_expressions(chosen, (ast.Await, ast.AsyncFor, ast.AsyncWith))
    call = f"{'await ' if waits else ''}{f'{owner}.' if owner else ''}{name}({', '.join(takes)})"
    left = "return " if returns else f"{', '.join(gives)} = " if gives else ""
    margin = source.margin(chosen[0])
    called = f"{margin}{left}{call}"
    made = _Made(name, takes, owner, waits, gives if not returns else [])
    return _placed(source, around, scope, made, chosen, (first, last), called, margin)


class _Made(NamedTuple):
    name: str
    takes: list[str]
    owner: str | None  # "self", for a method
    waits: bool
    gives: list[str]


def names_of_all(body: Sequence[ast.stmt]) -> frozenset[str]:
    return frozenset().union(*(names_of(each).read for each in body))


def _statements(source: _Source, begin: Place, end: Place) -> tuple[list[ast.AST], list[ast.stmt]]:
    """What is around the statements chosen, from the module down, and themselves."""
    if begin >= end:
        raise CannotExtract("Select the statements first")
    around: list[ast.AST] = [source.tree]
    body = source.tree.body
    while True:
        touched = [each for each in body if _span(each)[0] < end and _span(each)[1] > begin]
        if touched and all(begin <= _span(each)[0] and _span(each)[1] <= end for each in touched):
            return around, touched
        inner = [each for each in bodies_of(touched[0]) if _span(each[0])[0] < end and _span(each[-1])[1] > begin] if len(touched) == 1 else []
        if len(inner) != 1:
            raise CannotExtract(_WHOLE_LINES)
        around.append(touched[0])
        body = inner[0]


def _region(source: _Source, chosen: Sequence[ast.stmt], begin: Place, end: Place) -> tuple[int, int]:
    """The lines that move, with the comments chosen above and below."""
    if source.is_elif(chosen[0]):
        raise CannotExtract("An elif goes with the if above it")
    (top, indent), (bottom, stop) = _span(chosen[0])[0], _span(chosen[-1])[1]
    if source.lines[top][:indent].strip() or not _is_comment(source.lines[bottom][stop:]):
        raise CannotExtract("The statements are not on lines of their own")
    first, last = min(top, begin[0]), max(bottom, end[0])
    if not all(_is_comment(source.lines[line]) for line in (*range(first, top), *range(bottom + 1, last + 1))):
        raise CannotExtract(_WHOLE_LINES)
    return first, last


def _is_comment(line: bytes) -> bool:
    return not line.strip() or line.strip().startswith(b"#")


def _check_moves(chosen: Sequence[ast.stmt], scope: ast.AST) -> bool:
    """Whether the function returns for the one it is taken from. Refuses what means something else in another function."""
    if isinstance(scope, ast.ClassDef):
        raise CannotExtract("These lines make the class: they cannot be elsewhere")
    if own_expressions(chosen, (ast.Yield, ast.YieldFrom)):
        raise CannotExtract("A yield gives its value to who called this function")
    inside = list(own_statements(chosen))
    if any(isinstance(each, ast.Delete) and names_of(each).given for each in inside):
        raise CannotExtract("A del takes the name away here only")
    if any(isinstance(each, ast.ImportFrom) and each.module == "__future__" for each in inside) or scope.body[0] is chosen[0] and _is_text(chosen[0]):
        raise CannotExtract("This begins the file, or the function: it stays there")
    if any(isinstance(each, ast.ImportFrom) and each.names[0].name == "*" for each in inside):
        raise CannotExtract("An import of * gives names that are not said")
    if _leaves_a_loop(chosen):
        raise CannotExtract("A break or continue is of a loop that stays here")
    shared = {name for each in own_statements(scope.body) if isinstance(each, (ast.Global, ast.Nonlocal)) for name in each.names}
    if shared & frozenset().union(*(names_of(each).given for each in chosen)) or any(isinstance(each, (ast.Global, ast.Nonlocal)) for each in inside):
        raise CannotExtract("A global or nonlocal name is given a value")
    if not any(isinstance(each, ast.Return) for each in inside):
        return False
    if not always_leaves(chosen):
        raise CannotExtract("A return leaves this function on some ways only")
    return True


def _is_text(statement: ast.stmt) -> bool:
    return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)


def _leaves_a_loop(body: Sequence[ast.stmt]) -> bool:
    for each in body:
        if isinstance(each, (ast.Break, ast.Continue)):
            return True
        if isinstance(each, (*_FUNCTIONS, ast.ClassDef)):
            continue
        if any(_leaves_a_loop(inner) for inner in ([each.orelse] if isinstance(each, _LOOPS) else bodies_of(each))):
            return True
    return False


def _exchanged(around: Sequence[ast.AST], scope: ast.AST, chosen: Sequence[ast.stmt], returns: bool) -> tuple[frozenset[str], frozenset[str]]:
    """What the function takes and gives."""
    asked, sure = flow_of(chosen)
    given = _given_in(chosen)
    inside = {id(each) for each in own_statements(chosen)}
    others = [each for each in own_statements(scope.body) if id(each) not in inside]
    makers = [each for each in others if isinstance(each, (*_FUNCTIONS, ast.ClassDef))]
    _check_shared(makers, names_of_all(chosen), given)

    has = frozenset(arguments_of(scope)) if isinstance(scope, _FUNCTIONS) else frozenset()
    in_loop = [each for node in around[around.index(scope) + 1 :] if isinstance(node, _LOOPS) for each in own_statements([node])]
    earlier = [each for each in others if _span(each)[0] < _span(chosen[0])[0]]
    had = has.union(*(names_of(each, inside=False).given for each in (*earlier, *in_loop) if not _is_shared(scope, each)))
    had_surely = sure_before(scope.body, chosen[0], has)
    outer = frozenset().union(*(_locals(node) for node in around[: around.index(scope)] if isinstance(node, _FUNCTIONS)))
    of_others = frozenset().union(*(names_of(each).read for each in makers), *(_later(each) for each in others))

    gives = frozenset() if returns else given & needed_after(scope.body, chosen[-1], of_others)
    unsure = gives - sure
    if unsure - had:
        raise CannotExtract(f"{min(unsure - had)} may have no value at the end of these lines")
    takes = (asked & had) | unsure
    read_anyway = frozenset().union(*(names_of(each, inside=False).read for each in chosen)) & asked
    if missing := takes - had_surely - read_anyway:
        raise CannotExtract(f"{min(missing)} may have no value before these lines")
    return takes | (asked & (outer - _given_in(scope.body))), gives


def _given_in(body: Sequence[ast.stmt]) -> frozenset[str]:
    return frozenset().union(*(names_of(each).given for each in body))


def _later(statement: ast.stmt) -> frozenset[str]:
    """What its lambdas read, whenever they are called."""
    waiting: list[ast.AST] = [child for child in ast.iter_child_nodes(statement) if not isinstance(child, ast.stmt)]
    found: frozenset[str] = frozenset()
    while waiting:
        node = waiting.pop()
        if isinstance(node, (ast.Lambda, ast.GeneratorExp)):
            found |= names_of(node).read
        waiting += [child for child in ast.iter_child_nodes(node) if not isinstance(child, ast.stmt)]
    return found


def _check_shared(makers: Sequence[ast.stmt], read: frozenset[str], given: frozenset[str]) -> None:
    """A function of these lines' function sees its names change; it would not see those of another."""
    for each in makers:
        names = names_of(each).read & given
        if each.name in read and names:
            raise CannotExtract(f"{each.name} reads {min(names)}, which these lines change")


def _is_shared(scope: ast.AST, statement: ast.stmt) -> bool:
    """What a function finds by itself: the functions, classes and modules of this file."""
    return isinstance(scope, ast.Module) and isinstance(statement, (*_FUNCTIONS, ast.ClassDef, ast.Import, ast.ImportFrom))


def _locals(function: Function) -> frozenset[str]:
    return frozenset(arguments_of(function)).union(*(names_of(each, inside=False).given for each in own_statements(function.body)))


def _owner(around: Sequence[ast.AST], scope: ast.AST, read: frozenset[str]) -> str | None:
    """`self`, when the lines are in a method and use it: they become one too."""
    if not isinstance(scope, _FUNCTIONS) or not isinstance(around[around.index(scope) - 1], ast.ClassDef):
        return None
    names = [*scope.args.posonlyargs, *scope.args.args]
    is_static = any(isinstance(each, ast.Name) and each.id == "staticmethod" for each in scope.decorator_list)
    return names[0].arg if names and not is_static and read & {names[0].arg, "super"} else None


def _order(around: Sequence[ast.AST], scope: ast.AST) -> dict[str, int]:
    names: list[str] = []
    for node in around[: around.index(scope) + 1]:
        if isinstance(node, ast.ClassDef):
            continue
        names += arguments_of(node) if isinstance(node, _FUNCTIONS) else []
        for each in own_statements(node.body):
            names += sorted(names_of(each, inside=False).given)
    return {name: at for at, name in reversed(list(enumerate(names)))}


def _first_given(chosen: Sequence[ast.stmt], name: str) -> int:
    return next((at for at, each in enumerate(own_statements(chosen)) if name in names_of(each, inside=False).given), 0)


def _placed(source: _Source, around, scope, made: _Made, chosen, region: tuple[int, int], called: str, margin: str) -> Extracted:
    first, last = region
    call_at = len(called[: called.index(f"{made.name}(")].encode())
    replaced = ((first, 0), (last, len(source.lines[last])))
    if made.owner is not None:
        top = _span(scope)[0][1]
        end = _span(scope)[1][0]
        spaces = source.margin(scope)
        code = _code(source, chosen, region, made, spaces, spaces + source.margin(scope.body[0])[top:], scope)
        named = [(first, call_at), (end - (last - first) + 2 + len(_decorators(scope)), _name_byte(made, spaces))]
        if end == last:
            return Extracted([(*replaced, f"{called}\n\n{code}")], made.name, named[::-1])
        place = (end, len(source.lines[end]))
        return Extracted([(*replaced, called), (place, place, f"\n\n{code}")], made.name, named[::-1])
    code = _code(source, chosen, region, made, "", "    ", scope)
    statement = around[1] if len(around) > 1 else None
    line = first if statement is None else source.above_comments(source.start_of(statement)[0])
    above = "\n\n" if line and source.lines[line - 1].strip() else ""
    made_at = (line + len(above), _name_byte(made, ""))
    put = f"{above}{code}\n\n\n"
    named = [made_at, (first + put.count("\n"), call_at)]
    if line == first:
        return Extracted([(*replaced, put + called)], made.name, named)
    return Extracted([((line, 0), (line, 0), put), (*replaced, called)], made.name, named)


def _name_byte(made: _Made, spaces: str) -> int:
    return len(f"{spaces}{'async ' if made.waits else ''}def ".encode())


def _decorators(scope: ast.AST) -> list[str]:
    is_of_class = any(isinstance(each, ast.Name) and each.id == "classmethod" for each in scope.decorator_list)
    return ["@classmethod"] if is_of_class else []


def _code(source: _Source, chosen, region: tuple[int, int], made: _Made, spaces: str, inner: str, scope: ast.AST) -> str:
    head = [f"{spaces}{each}" for each in (_decorators(scope) if made.owner else [])]
    takes = ", ".join(([made.owner] if made.owner else []) + made.takes)
    head.append(f"{spaces}{'async ' if made.waits else ''}def {made.name}({takes}):")
    fixed = _inside_texts(chosen)
    margin = source.margin(chosen[0])
    lines = [source.lines[at].decode() for at in range(region[0], region[1] + 1)]
    moved = [line if at in fixed else f"{inner}{line.removeprefix(margin)}" if line.strip() else "" for at, line in enumerate(lines, region[0])]
    return "\n".join([*head, *moved, *([f"{inner}return {', '.join(made.gives)}"] if made.gives else [])])


def _inside_texts(chosen: Sequence[ast.stmt]) -> set[int]:
    """The lines that begin inside a string: what is before their words is the string's."""
    texts = [node for each in chosen for node in ast.walk(each) if isinstance(node, (ast.Constant, ast.JoinedStr)) and node.end_lineno > node.lineno]
    return {line for text in texts for line in range(text.lineno, text.end_lineno)}


# The text


def _span(node: ast.AST) -> tuple[Place, Place]:
    return (node.lineno - 1, node.col_offset), (node.end_lineno - 1, node.end_col_offset)


def _parsed(text: str) -> ast.Module:
    """A script's `%matplotlib inline` and `!ls` are read as comments of as many letters."""
    try:
        return ast.parse(text)
    except SyntaxError:
        return ast.parse(re.sub(r"(?m)^(\s*)[%!]", r"\1#", text))


class _Source:
    """Lines and their bytes, as the parser and the editor count them."""

    def __init__(self, text: str):
        self.lines = [line.encode() for line in text.split("\n")]
        try:
            self.tree = _parsed(text)
        except (SyntaxError, ValueError, RecursionError) as error:
            raise CannotExtract(f"Python cannot read this file: {getattr(error, 'msg', error)}, line {getattr(error, 'lineno', '?')}") from None

    def between(self, begin: Place, end: Place) -> str:
        lines = self.lines[begin[0] : end[0] + 1]
        lines[-1] = lines[-1][: end[1]]
        lines[0] = lines[0][begin[1] :]
        return b"\n".join(lines).decode()

    def trimmed(self, begin: Place, end: Place) -> tuple[Place, Place]:
        """Without the blanks at both ends."""
        begin, end = min(begin, end), max(begin, end)
        while begin < end and not self.lines[begin[0]][begin[1] :].strip():
            begin = (begin[0] + 1, 0)
        while begin < end and not self.lines[end[0]][: end[1]].strip():
            end = (end[0] - 1, len(self.lines[end[0] - 1]))
        if begin >= end:
            return begin, begin
        begins, ends = self.lines[begin[0]][begin[1] :], self.lines[end[0]][: end[1]]
        return (begin[0], begin[1] + len(begins) - len(begins.lstrip())), (end[0], len(ends.rstrip()))

    def start_of(self, statement: ast.stmt) -> Place:
        """With the decorators above it, which begin one byte after their @."""
        decorators = getattr(statement, "decorator_list", [])
        return min([_span(statement)[0], *((_span(each)[0][0], _span(statement)[0][1]) for each in decorators)])

    def is_elif(self, statement: ast.stmt) -> bool:
        line, byte = _span(statement)[0]
        return isinstance(statement, ast.If) and self.lines[line][byte:].startswith(b"elif")

    def margin(self, statement: ast.stmt) -> str:
        line, indent = _span(statement)[0]
        return self.lines[line][:indent].decode()

    def above_comments(self, line: int) -> int:
        """The comments right above a statement are about it: not those a file begins with, nor the line of a cell."""
        while line > 0 and self.lines[line - 1].startswith(b"#") and not self.lines[line - 1].startswith((b"#!", b"# %%", b"#%%", b"# -*-")):
            line -= 1
        return line
