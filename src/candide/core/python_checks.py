"""How much a Python type checker says: all of it in a project that uses one, else only what is surely wrong. Code that never
met a type checker works and gets hundreds of errors from it, among which a real one is lost."""

from __future__ import annotations

import pathlib
import tomllib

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
_GUESSES = ("Cannot access attribute", "Cannot assign to attribute", "Cannot delete attribute", "No overloads for")

EVERYTHING = {"typeCheckingMode": "standard"}
QUIET = {"typeCheckingMode": "off", "diagnosticSeverityOverrides": _SURE}

_OWN_FILES = ("pyrightconfig.json", "mypy.ini", ".mypy.ini", "ty.toml", "pyrefly.toml")
_CHECKERS = ("pyright", "basedpyright", "mypy", "ty", "pyrefly")
_MOST_BYTES = 1 << 20
CONFIGURATIONS = frozenset({*_OWN_FILES, "pyproject.toml", "setup.cfg"})


def uses_a_type_checker(root: pathlib.Path) -> bool:
    return (
        any((root / name).is_file() for name in _OWN_FILES)
        or not _tools(root / "pyproject.toml").keys().isdisjoint(_CHECKERS)
        or "\n[mypy" in "\n" + _text(root / "setup.cfg")
    )


def is_a_guess(message: str) -> bool:
    return message.startswith(_GUESSES)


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
