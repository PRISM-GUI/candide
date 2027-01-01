"""What a Python module offers those who import it: its names without an underscore, or those of its `__all__`."""

from __future__ import annotations

import ast
import pathlib
import warnings
from collections.abc import Iterator

from candide.core.interface import EXPORT, READ_ONLY, Declared, Parameter

_A_CALL, _A_COROUTINE = "a value", "a coroutine"


def python_declarations(text: str, path: str) -> list[Declared]:
    """None of a file that does not parse, or that is private."""
    module = _module(path)
    if module is None:
        return []
    try:
        with warnings.catch_warnings(action="ignore"):  # of its strings: not ours to tell
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    given = _all(tree)
    named = [each for each in _body(tree.body, module, path, in_class=False)]
    if path.endswith("__init__.py"):
        named += _exports(tree, module, path)
    first = len(module) + 1 if module else 0
    return [each for each in named if given is None or each.name[first:].partition(".")[0] in given]


def _module(path: str) -> str | None:
    parts = list(pathlib.PurePosixPath(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if parts[:1] in (["src"], ["python"], ["lib"]) and len(parts) > 1:
        parts = parts[1:]
    return None if any(part.startswith("_") for part in parts) else ".".join(parts)


def _all(tree: ast.Module) -> set[str] | None:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets):
            try:
                return {str(name) for name in ast.literal_eval(node.value)}
            except (ValueError, TypeError):
                return None
    return None


def _exports(tree: ast.Module, module: str, path: str) -> Iterator[Declared]:
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").split(".")[0] == module.split(".")[0]):
            for alias in node.names:
                name = alias.asname or alias.name
                if name != "*" and not name.startswith("_"):
                    yield Declared(EXPORT, f"{module}.{name}", ast.unparse(node), path, node.lineno)


def _body(nodes: list[ast.stmt], scope: str, path: str, in_class: bool) -> Iterator[Declared]:
    settable = {node.name for node in nodes if isinstance(node, ast.FunctionDef) and any(ast.unparse(mark) == f"{node.name}.setter" for mark in node.decorator_list)}
    for node in nodes:
        if isinstance(node, (ast.If, ast.Try)):  # as for an older Python
            yield from _body([*node.body, *node.orelse, *(each for handler in getattr(node, "handlers", []) for each in handler.body)], scope, path, in_class)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == "__init__" or not node.name.startswith("_"):
                yield from _function(node, scope, path, in_class, node.name in settable)
        elif isinstance(node, ast.ClassDef):
            if not node.name.startswith("_"):
                yield Declared("class", _within(scope, node.name), _class_said(node), path, node.lineno, bases=tuple(map(ast.unparse, node.bases)))
                yield from _body(node.body, _within(scope, node.name), path, in_class=True)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    yield Declared("variable", _within(scope, target.id), _line(node), path, node.lineno)


def _within(scope: str, name: str) -> str:
    return f"{scope}.{name}" if scope else name


def _line(node: ast.AST) -> str:
    text = ast.unparse(node).partition("\n")[0]
    return text if len(text) <= 200 else f"{text[:199]}\u2026"


def _class_said(node: ast.ClassDef) -> str:
    return f"class {node.name}({', '.join(map(ast.unparse, node.bases))})" if node.bases else f"class {node.name}"


def _function(node: ast.FunctionDef | ast.AsyncFunctionDef, scope: str, path: str, in_class: bool, is_settable: bool) -> Iterator[Declared]:
    marks = {ast.unparse(each).rpartition(".")[2] for each in node.decorator_list}
    if "overload" in marks or marks & {"setter", "deleter"}:
        return
    said = f"{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {node.name}({ast.unparse(node.args)})"
    said += f" -> {ast.unparse(node.returns)}" if node.returns else ""
    if marks & {"property", "cached_property"}:
        yield Declared("variable", _within(scope, node.name), said, path, node.lineno, qualifiers=() if is_settable else (READ_ONLY,))
        return
    parameters = _parameters(node.args)
    if in_class and "staticmethod" not in marks and node.args.posonlyargs + node.args.args:
        parameters = parameters[1:]
    yield Declared(
        "function", _within(scope, node.name), said, path, node.lineno, parameters=tuple(parameters), pure="abstractmethod" in marks,
        result=_A_COROUTINE if isinstance(node, ast.AsyncFunctionDef) else _A_CALL, constructor=node.name == "__init__",
        qualifiers=("static",) if marks & {"staticmethod", "classmethod"} else (),
    )


def _parameters(given: ast.arguments) -> list[Parameter]:
    placed = [*given.posonlyargs, *given.args]
    needed = len(placed) - len(given.defaults)
    found = [Parameter(each.arg, optional=at >= needed, by_name=at >= len(given.posonlyargs)) for at, each in enumerate(placed)]
    if given.vararg:
        found.append(Parameter(f"*{given.vararg.arg}", optional=True))
    found += [Parameter(each.arg, optional=value is not None, by_name=True, only_by_name=True) for each, value in zip(given.kwonlyargs, given.kw_defaults)]
    if given.kwarg:
        found.append(Parameter(f"**{given.kwarg.arg}", optional=True, only_by_name=True))
    return found
