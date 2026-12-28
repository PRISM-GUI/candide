"""How much a Python type checker says: all of it in a project that uses one, else only what is surely wrong. Code that never
met a type checker works and gets hundreds of errors from it, among which a real one is lost."""

from __future__ import annotations

import ast
import functools
import pathlib
import re
import tomllib
from collections.abc import Callable, Collection, Iterable

from candide.core.files import read_regular

# https://docs.basedpyright.com/latest/configuration/config-files/#type-check-rule-overrides
_SURE = {
    "reportUndefinedVariable": "error",
    "reportCallIssue": "error",
    "reportAttributeAccessIssue": "error",
    "reportUnusedCoroutine": "error",
    "reportUnhashable": "error",
    "reportAbstractUsage": "error",
    "reportMissingImports": "warning",
    "reportPossiblyUnbound": "warning",
    "reportRedeclaration": "warning",
    "reportAssertAlwaysTrue": "warning",
    "reportInvalidStringEscapeSequence": "warning",
    "reportSelfClsParameterName": "warning",
    "reportUnsupportedDunderAll": "warning",
}
# The two rules that find `np.arrray` and a missing argument also guess what an object without exact types may hold.
_GUESSES = ("Cannot access attribute", "Cannot assign to attribute", "Cannot delete attribute", "No overloads for", "Argument expression after **")

_UNKNOWN = re.compile(r'"(?P<name>\w+)" is not a known attribute of module "(?P<module>[\w.]+)"')
_NOT_IMPORTED = re.compile(r'"\w+" is unknown import symbol')
_NOT_DEFINED = re.compile(r'"\w+" is not defined')

EVERYTHING = {"typeCheckingMode": "standard"}
QUIET = {"typeCheckingMode": "off", "diagnosticSeverityOverrides": _SURE}

_OWN_FILES = ("pyrightconfig.json", "mypy.ini", ".mypy.ini")
_CHECKERS = ("pyright", "basedpyright", "mypy")  # not ty nor pyrefly: they judge otherwise, and one is a language server to choose
_MOST_BYTES = 1 << 20
CONFIGURATIONS = frozenset({*_OWN_FILES, "pyproject.toml", "setup.cfg"})


def uses_a_type_checker(root: pathlib.Path) -> bool:
    return (
        any((root / name).is_file() for name in _OWN_FILES)
        or not _tools(root / "pyproject.toml").keys().isdisjoint(_CHECKERS)
        or "\n[mypy" in "\n" + _text(root / "setup.cfg")
    )


def is_sure(rule: str) -> bool:
    """Whether a problem of this rule is told in every project; one without a rule is of the syntax."""
    return rule in _SURE or not rule.startswith("report")


def is_a_guess(message: str) -> bool:
    return message.startswith(_GUESSES)


def names_a_module(message: str, files: Iterable[str]) -> bool:
    """Whether the unknown attribute is a module of the project: `pack.part` is there once anything imports it."""
    if (said := _UNKNOWN.fullmatch(message)) is None:
        return False
    module = f"/{said['module'].replace('.', '/')}/{said['name']}"
    return any(f"/{file}".endswith((f"{module}.py", f"{module}/__init__.py")) for file in files)


class CompiledNames:
    """Tells the names a checker cannot know: a module of the project takes all those of a compiled one (`from ._core import *`), that has no stub."""

    def __init__(self, files: Collection[str], read: Callable[[str], str | None]):
        self._files, self._read = files, read
        self._takes = functools.cache(self._takes_compiled)
        self._imports = functools.cache(self._parse)

    def may_hold(self, message: str, path: str, line: int) -> bool:
        """Whether what `message` says is unknown, at a line of `path` (from 0), may be such a name."""
        if _NOT_DEFINED.fullmatch(message):
            return self._takes(path)
        if said := _UNKNOWN.fullmatch(message):
            return any(map(self._takes, self._module(said["module"].split("."))))
        if not _NOT_IMPORTED.fullmatch(message):
            return False
        at = [each for each in self._imports(path) if each.lineno <= line + 1 <= (each.end_lineno or each.lineno)]
        return any(self._takes(file) for each in at for file in self._imported(path, each))

    def _takes_compiled(self, path: str) -> bool:
        stars = [each for each in self._imports(path) if any(name.name == "*" for name in each.names)]
        return any(each.module and self._is_of_the_project(each) and not self._imported(path, each) for each in stars)

    def _is_of_the_project(self, node: ast.ImportFrom) -> bool:
        return bool(node.level or self._module(node.module.split(".")[:1]))

    def _imported(self, path: str, node: ast.ImportFrom) -> list[str]:
        parts = node.module.split(".") if node.module else []
        if not node.level:
            return self._module(parts)
        folder = pathlib.PurePosixPath(path).parents[min(node.level, len(pathlib.PurePosixPath(path).parents)) - 1]
        return [file for file in _files_of("/".join([*(() if str(folder) == "." else (str(folder),)), *parts])) if file in self._files]

    def _module(self, parts: list[str]) -> list[str]:
        names = tuple(f"/{file}" for file in _files_of("/".join(parts)))
        return [file for file in self._files if f"/{file}".endswith(names)]

    def _parse(self, path: str) -> list[ast.ImportFrom]:
        try:
            return [node for node in ast.walk(ast.parse(self._read(path) or "")) if isinstance(node, ast.ImportFrom)]
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return []


def _files_of(module: str) -> list[str]:
    return [f"{module}{end}" for end in (".py", ".pyi", "/__init__.py", "/__init__.pyi")]


def _tools(pyproject: pathlib.Path) -> dict:
    try:
        tools = tomllib.loads(_text(pyproject)).get("tool", {})
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}
    return tools if isinstance(tools, dict) else {}


def _text(file: pathlib.Path) -> str:
    try:
        return read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, ValueError):
        return ""
