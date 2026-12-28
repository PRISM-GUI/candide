"""What a project sets up for pyright, which basedpyright reads as its own: it then turns on rules that pyright does not have, or leaves off,
and none of the client's settings counts. What it reports beyond what the project asked for is left out here."""

from __future__ import annotations

import fnmatch
import json
import pathlib
import re
import tomllib
from typing import NamedTuple

from candide.core.files import read_regular

_MOST_BYTES = 1 << 20
# Off in pyright's "standard", its mode when a project names none: https://docs.basedpyright.com/latest/configuration/config-files/#diagnostic-settings-defaults
_LEFT_OFF = frozenset(f"report{name}" for name in (
    "Any", "CallInDefaultInitializer", "ConstantRedefinition", "DuplicateImport", "EmptyAbstractUsage", "ExplicitAny", "IgnoreCommentWithoutRule",
    "ImplicitAbstractClass", "ImplicitOverride", "ImplicitRelativeImport", "ImplicitStringConcatenation", "ImportCycles",
    "IncompatibleUnannotatedOverride", "IncompleteStub", "InconsistentConstructor", "InvalidAbstractMethod", "InvalidCast", "InvalidStubStatement",
    "MatchNotExhaustive", "MissingParameterType", "MissingSuperCall", "MissingTypeArgument", "MissingTypeStubs", "PrivateLocalImportUsage", "PrivateUsage",
    "PropertyTypeMismatch", "SelfClsDefault", "UnannotatedClassAttribute", "UninitializedInstanceVariable", "UnknownArgumentType", "UnknownLambdaType",
    "UnknownMemberType", "UnknownParameterType", "UnknownVariableType", "UnnecessaryCast", "UnnecessaryComparison", "UnnecessaryContains",
    "UnnecessaryIsInstance", "UnnecessaryTypeIgnoreComment", "UnsafeMultipleInheritance", "UntypedBaseClass", "UntypedClassDecorator",
    "UntypedFunctionDecorator", "UntypedNamedTuple", "UnusedCallResult",
))
_HINTS = frozenset(f"report{name}" for name in (
    "UnusedImport", "UnusedClass", "UnusedFunction", "UnusedVariable", "TypeCommentUsage", "Deprecated", "Unreachable", "UnusedParameter",
))
_ASKS_MORE = re.compile(r"^[ \t]*#[ \t]*pyright:[ \t]*(?:strict|basic|standard|report)", re.MULTILINE)
_BESIDE_JSON = re.compile(r'("(?:[^"\\]|\\.)*"?)|//[^\n]*|/\*(?:.*?\*/|.*)', re.DOTALL)
_LAST_COMMA = re.compile(r",(\s*[}\]])")


class PyrightSettings(NamedTuple):
    rules: frozenset[str]  # those it names
    files: tuple[str, ...]  # what pyright looks at, as patterns; all of them when it does not say

    def left_out(self, text: str) -> frozenset[str]:
        """The rules of a file with this `text`: a comment there may ask for more."""
        return frozenset() if _ASKS_MORE.search(text) else _LEFT_OFF - self.rules

    def only_hints(self, rule: str) -> bool:
        return rule in _HINTS - self.rules

    def looks_at(self, path: str) -> bool:
        return not self.files or any(_covers(pattern, path) for pattern in self.files)


def pyright_settings(root: pathlib.Path) -> PyrightSettings | None:
    """None when the project has none, or says how strict they are: basedpyright follows that."""
    said = _of_json(_text(root / "pyrightconfig.json")) or _of_pyproject(_text(root / "pyproject.toml"))
    if not said or "typeCheckingMode" in said or "strict" in said:
        return None
    files = said.get("include")
    return PyrightSettings(frozenset(said), tuple(each for each in files if isinstance(each, str)) if isinstance(files, list) else ())


def _covers(pattern: str, path: str) -> bool:
    plain = pattern.removeprefix("./").rstrip("/")
    asked = "/" + plain.replace("**/", "*")
    return plain in ("", ".") or fnmatch.fnmatchcase(f"/{path}", asked) or fnmatch.fnmatchcase(f"/{path}", f"{asked}/*")


def _of_json(text: str) -> dict:
    plain = _LAST_COMMA.sub(r"\1", _BESIDE_JSON.sub(lambda found: found[1] or "", text))
    try:
        said = json.loads(plain)
    except (ValueError, RecursionError):
        return {}
    return said if isinstance(said, dict) else {}


def _of_pyproject(text: str) -> dict:
    try:
        tools = tomllib.loads(text).get("tool", {})
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}
    said = tools.get("pyright") if isinstance(tools, dict) and "basedpyright" not in tools else None
    return said if isinstance(said, dict) else {}


def _text(file: pathlib.Path) -> str:
    try:
        return read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, ValueError):
        return ""
