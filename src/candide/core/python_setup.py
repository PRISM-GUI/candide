"""What a project without a [project] table asks for, in its setup.py or setup.cfg. Its code is read, never run: what a setup.py
computes is not known, only the texts it holds."""

from __future__ import annotations

import ast
import configparser
import pathlib
from collections.abc import Iterator

from candide.core.files import read_regular

_MOST_BYTES = 500_000
_DEEPEST = 20  # names that stand for others
_MOST_PARTS = 10_000  # lists, and packages in them, of the whole file: one list may be named again and again

Needs = list[tuple[str, list[str]]]  # what asks ("" for the project itself, or an extra), and the packages


def needs_in_setup(root: pathlib.Path) -> Needs:
    return [(place, needs) for place, needs in _in_code(_text(root / "setup.py")) if needs] + needs_in_settings(root)


def extras_in_setup(root: pathlib.Path) -> dict[str, list[str]]:
    """Each extra, with the packages it asks for: none for one whose packages are computed, which can be installed as well."""
    return {place: needs for place, needs in [*needs_in_settings(root), *_in_code(_text(root / "setup.py"))] if place}


def needs_in_settings(root: pathlib.Path) -> Needs:
    return _in_settings(_text(root / "setup.cfg"))


def _text(path: pathlib.Path) -> str:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False).decode("utf-8-sig")
    except (OSError, ValueError):
        return ""


def _in_code(text: str) -> Needs:
    try:
        tree = ast.parse(text)
        names = dict(_assigned(tree))
        given = {word.arg: word.value for call in _calls_of_setup(tree) for word in call.keywords if word.arg}
        extras = _known(given.get("extras_require"), names)
        found = [("", given.get("install_requires"))]
        if isinstance(extras, ast.Dict):
            found += [(key.value, value) for key, value in zip(extras.keys, extras.values) if isinstance(key, ast.Constant) and isinstance(key.value, str)]
        budget = iter(range(_MOST_PARTS))
        return [(place, _texts(node, names, budget)) for place, node in found]
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []


def _calls_of_setup(tree: ast.Module) -> Iterator[ast.Call]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")) == "setup":
            yield node


def _assigned(tree: ast.Module) -> Iterator[tuple[str, ast.expr]]:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            yield from ((target.id, node.value) for target in node.targets if isinstance(target, ast.Name))


def _known(node: ast.expr | None, names: dict[str, ast.expr]) -> ast.expr | None:
    for _ in range(_DEEPEST):
        if not isinstance(node, ast.Name):
            return node
        node = names.get(node.id)
    return None


def _texts(node: ast.expr | None, names: dict[str, ast.expr], budget: Iterator[int]) -> list[str]:
    """Of a list, a sum of lists, or a text with a package on each line. ValueError when the file asks for more than `budget`."""
    found: list[str] = []
    left = [node]
    while left:
        _spend(budget)
        node = _known(left.pop(), names)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left += [node.right, node.left]
        elif isinstance(node, (ast.List, ast.Tuple)):
            found += [each.value for each in node.elts if _spend(budget) and isinstance(each, ast.Constant) and isinstance(each.value, str)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found += [line for line in _lines(node.value) if _spend(budget)]
    return found


def _spend(budget: Iterator[int]) -> bool:
    if next(budget, None) is None:
        raise ValueError("a setup.py that asks for too much")
    return True


def _in_settings(text: str) -> Needs:
    said = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        said.read_string(text)
    except configparser.Error:
        return []
    extras = dict(said["options.extras_require"]) if said.has_section("options.extras_require") else {}
    found = [("", said.get("options", "install_requires", fallback="")), *extras.items()]
    return [(place, needs) for place, value in found if (needs := _lines(value))]


def _lines(text: str) -> list[str]:
    return [line for each in text.replace(";\n", "\n").splitlines() if (line := each.strip()) and not line.startswith("#")]
