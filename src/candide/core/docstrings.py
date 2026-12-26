"""The documentation of a function, to fill in: what it takes, gives and raises, in the way the file, or its neighbours, are
documented. A snippet to put above the function, or in it for Python. No window here."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple

from candide.core.python_source import CannotChange, Place, parsed
from candide.core.signature_text import Signature, signature_at
from candide.core.snippets import escaped

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = (*_FUNCTIONS, ast.ClassDef, ast.Lambda)
_STYLES = {
    "numpy": re.compile(r"^[ \t]*(Parameters|Returns|Yields|Raises)\n[ \t]*-{5,}[ \t]*$", re.M),
    "google": re.compile(r"^[ \t]*(Args|Arguments|Returns|Yields|Raises):[ \t]*$", re.M),
    "sphinx": re.compile(r"^[ \t]*:(param|returns?|raises)\b[^\n:]*:", re.M),
}
_DOCUMENTED_ABOVE = ("c", "cpp", "javascript", "typescript", "java", "rust", "go", "arduino")


class Blank(NamedTuple):
    at: Place
    snippet: str  # its other lines take the margin of the line it goes to


class _Told(NamedTuple):
    parameters: list[tuple[str, str, bool]]  # name, type, whether it can be left out
    gives: str | None  # its type; None: nothing
    yields: bool
    raises: list[str]


class _Stops:
    """Places to fill in, numbered as they are written."""

    def __init__(self) -> None:
        self._last = 0

    def __call__(self, words: str = "...") -> str:
        self._last += 1
        return f"${{{self._last}:{words}}}"


def style_of(texts: Iterable[str]) -> str:
    """The first of them that has one says it; numpy's when none does."""
    for text in texts:
        counts = {style: len(pattern.findall(text)) for style, pattern in _STYLES.items()}
        if any(counts.values()):
            return max(counts, key=counts.__getitem__)
    return "numpy"


def blank_for(text: str, line: int, language: str, style: str = "numpy") -> Blank:
    """For the function at `line`. CannotChange: and why."""
    if language == "python":
        return _python(text, line, style)
    if language not in _DOCUMENTED_ABOVE:
        raise CannotChange("Only functions of Python, C, C++, JavaScript, TypeScript, Rust and Go are documented so far")
    lines = text.split("\n")
    signature = signature_at(lines, line, language)
    above = lines[signature.line - 1].strip() if signature.line else ""
    if above.endswith("*/") or above.startswith(("///", "//!")) or language == "go" and above.startswith("//"):
        raise CannotChange(f"{signature.name} is documented already")
    row = lines[signature.line]
    return Blank((signature.line, len(row) - len(row.lstrip())), _above(signature, language, text))


# Python


def _python(text: str, line: int, style: str) -> Blank:
    try:
        tree = parsed(text)
    except (SyntaxError, ValueError):
        raise CannotChange("Python cannot read this file as it is") from None
    if (node := _innermost(tree, line + 1)) is None:
        raise CannotChange("Put the caret in a function or a class")
    if ast.get_docstring(node, clean=False) is not None:
        raise CannotChange(f"{node.name} is documented already")
    first = node.body[0]
    lines = text.split("\n")
    start = min([first.lineno, *(each.lineno for each in getattr(first, "decorator_list", ()))])
    if lines[start - 1].encode()[: first.col_offset].strip():
        raise CannotChange(f"Put what is in {node.name} on lines of its own first")
    stops = _Stops()
    said = [f'"""{stops("What it does." if isinstance(node, _FUNCTIONS) else "What it is.")}']
    if isinstance(node, _FUNCTIONS):
        said += _sections(_told(node, _in_class(tree, node)), style, stops)
    if len(said) == 1:
        return Blank((_first_line(lines, node, start, first.col_offset), first.col_offset), f'{said[0]}"""\n')
    return Blank((_first_line(lines, node, start, first.col_offset), first.col_offset), "\n".join([*said, '"""', ""]))


def _first_line(lines: list[str], node: ast.AST, start: int, margin: int) -> int:
    """Above the comments that come before the first statement."""
    at = start - 1
    while at > node.lineno and lines[at - 1].lstrip().startswith("#") and len(lines[at - 1]) - len(lines[at - 1].lstrip()) == margin:
        at -= 1
    return at


def _innermost(tree: ast.AST, line: int) -> ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | None:
    found = None
    for node in ast.walk(tree):  # the outer ones first
        if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            begin = min([node.lineno, *(each.lineno for each in node.decorator_list)])
            if begin <= line <= node.end_lineno:
                found = node
    return found


def _in_class(tree: ast.AST, function: ast.AST) -> bool:
    return any(isinstance(node, ast.ClassDef) and function in node.body for node in ast.walk(tree))


def _told(node: ast.FunctionDef | ast.AsyncFunctionDef, method: bool) -> _Told:
    own = list(_own(node))
    yields = any(isinstance(each, (ast.Yield, ast.YieldFrom)) for each in own)
    gives = any(isinstance(each, ast.Return) and each.value is not None and not _is_none(each.value) for each in own)
    kind = ast.unparse(node.returns) if node.returns is not None and not _is_none(node.returns) else ""
    if yields and (inner := re.fullmatch(r"[\w.]*(?:Iterator|Iterable|Generator)\[(.*)\]", kind)):
        kind = _parts(inner[1])[0]
    raised = [each.exc.func if isinstance(each.exc, ast.Call) else each.exc for each in own if isinstance(each, ast.Raise) and each.exc is not None]
    names = [ast.unparse(each) for each in raised if isinstance(each, (ast.Name, ast.Attribute))]
    names = [name for name in names if name.rpartition(".")[2][:1].isupper() and name != "NotImplementedError"]
    has_result = yields or gives or kind not in ("", "Never", "NoReturn")
    return _Told(list(_parameters(node, method)), kind if has_result else None, yields, list(dict.fromkeys(names)))


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef, method: bool) -> Iterator[tuple[str, str, bool]]:
    given = node.args
    plain = [*given.posonlyargs, *given.args]
    left_out = [*[False] * (len(plain) - len(given.defaults)), *[True] * len(given.defaults)]
    static = any(isinstance(each, ast.Name) and each.id == "staticmethod" for each in node.decorator_list)
    named = [(each.arg, _type(each), can) for each, can in zip(plain, left_out)][method and not static :]
    yield from named
    if given.vararg:
        yield f"*{given.vararg.arg}", _type(given.vararg), False
    yield from ((each.arg, _type(each), default is not None) for each, default in zip(given.kwonlyargs, given.kw_defaults))
    if given.kwarg:
        yield f"**{given.kwarg.arg}", _type(given.kwarg), False


def _type(given: ast.arg) -> str:
    if given.annotation is None:
        return ""
    if isinstance(given.annotation, ast.Constant) and isinstance(given.annotation.value, str):
        return given.annotation.value
    return ast.unparse(given.annotation)


def _own(node: ast.AST) -> Iterator[ast.AST]:
    """What runs with it: not the functions made in it."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, _SCOPES):
            yield child
            yield from _own(child)


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _parts(text: str) -> list[str]:
    """Between the commas that are in no bracket."""
    parts, depth = [""], 0
    for letter in text:
        depth += (letter in "([{") - (letter in ")]}")
        if letter == "," and not depth:
            parts.append("")
        else:
            parts[-1] += letter
    return [part.strip() for part in parts]


def _sections(told: _Told, style: str, stops: _Stops) -> list[str]:
    return {"numpy": _numpy, "google": _google, "sphinx": _sphinx}[style](told, stops)


def _numpy(told: _Told, stops: _Stops) -> list[str]:
    def section(title: str, entries: list[str]) -> list[str]:
        return ["", title, "-" * len(title), *(line for entry in entries for line in (entry, f"    {stops()}"))] if entries else []

    kinds = [" : ".join(filter(None, (name, ", ".join(filter(None, (escaped(kind), "optional" * can)))))) for name, kind, can in told.parameters]
    gives = [escaped(told.gives) or stops("type")] if told.gives is not None else []
    return [*section("Parameters", kinds), *section("Yields" if told.yields else "Returns", gives), *section("Raises", told.raises)]


def _google(told: _Told, stops: _Stops) -> list[str]:
    def section(title: str, entries: list[str]) -> list[str]:
        return ["", f"{title}:", *(f"    {entry}{': ' if entry else ''}{stops()}" for entry in entries)] if entries else []

    def named(name: str, kind: str, can: bool) -> str:
        about = ", ".join(filter(None, (escaped(kind), "optional" * can)))
        return f"{name} ({about})" if about else name

    gives = [escaped(told.gives)] if told.gives is not None else []
    return [*section("Args", [named(*each) for each in told.parameters]), *section("Yields" if told.yields else "Returns", gives), *section("Raises", told.raises)]


def _sphinx(told: _Told, stops: _Stops) -> list[str]:
    """The types stay in the code."""
    names = [f":param {name.replace('*', chr(92) * 4 + '*')}: {stops()}" for name, _kind, _can in told.parameters]
    gives = [f":{'yields' if told.yields else 'returns'}: {stops()}"] if told.gives is not None else []
    said = [*names, *gives, *(f":raises {name}: {stops()}" for name in told.raises)]
    return ["", *said] if said else []


# The others: a comment above


def _above(signature: Signature, language: str, text: str) -> str:
    stops = _Stops()
    if language == "go":
        return f"// {signature.name} {stops('does...')}\n"
    first = stops("What it does." if signature.is_function else "What it is.")
    if language == "rust":
        return f"/// {first}\n"
    sign = "\\\\" if language in ("c", "cpp", "arduino") and len(re.findall(r"\\param\b", text)) > text.count("@param") else "@"
    result = "returns" if language in ("javascript", "typescript") else "return"
    said = [f"{sign}param {f'{{{each.type}}} ' if each.type else ''}{each.name} {stops()}" for each in signature.parameters]
    said += [f"{sign}{result} {stops()}"] if signature.gives else []
    if len(re.findall(r"(?m)^\s*///", text)) > len(re.findall(r"(?m)^\s*/\*\*", text)):
        return "".join(f"/// {line}\n" for line in [first, *said])
    if not said:
        return f"/** {first} */\n"
    return "\n".join(["/**", *(f" * {line}" for line in [first, *said]), " */", ""])
