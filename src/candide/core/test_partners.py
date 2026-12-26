"""The tests of a file, or the file a test is about, by their names: `test_x.py` for `x.py`, `x_test.go`, `x.spec.ts`, `XTest.java`…
Without such a name, the tests that import the file."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable

from candide.core.files import read_regular

_FORMS = [re.compile(form) for form in (r"^(?:test|tst|tests)[_-](.+)$", r"^(.+)[_-](?:tests?|unittest|spec)$", r"^(.+)\.(?:test|spec|cy)$", r"^Test([A-Z].*)$", r"^(.+[a-z0-9])Tests?$")]
_FAMILIES = [
    {".c", ".cc", ".cpp", ".cxx", ".c++", ".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".mm", ".cu"},
    {".py", ".pyi", ".pyx", ".ipynb"},
    {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"},
    {".v", ".sv", ".vhd", ".vhdl"},
    {".f", ".f90", ".f95", ".f03", ".f08", ".for"},
]
_HEADERS = {".h", ".hh", ".hpp", ".hxx", ".pyi"}
_IMPORT = r"^[^\n]*(?:\bimport\b|\bfrom\b|\binclude\b|\brequire\b|\buse\b)[^\n]*(?<![\w-])%s(?![\w-])"
_MOST_TESTS = 3000
_MOST_BYTES = 1_000_000
_TEST_FOLDERS = {"test", "tests", "__tests__", "spec"}


def subject_of(path: str) -> str | None:
    """What the test is about, by its name; None for a file that is not one."""
    stem = pathlib.PurePosixPath(path).stem
    return next((found[1] for form in _FORMS if (found := form.match(stem))), stem if _in_tests(path) and stem not in ("conftest", "__init__") else None)


def _in_tests(path: str) -> bool:
    return bool(_TEST_FOLDERS & set(pathlib.PurePosixPath(path).parts[:-1]))


def partners(path: str, files: Iterable[str]) -> list[str]:
    """The other side: the closest folder first. Those of the very name; else tests that are about a part of the file."""
    subject = subject_of(path)
    kin = [each for each in files if each != path and each.lower().endswith(_kin_of(path))]
    if subject is None:
        name = _plain(pathlib.PurePosixPath(path).stem)
        tests = [(each, _plain(about)) for each in kin if (about := subject_of(each)) is not None]
        found = [each for each, about in tests if about == name] or [each for each, about in tests if about.startswith(f"{name}_")]
    else:
        code = [(each, _plain(pathlib.PurePosixPath(each).stem)) for each in kin if subject_of(each) is None]
        about = _plain(subject)
        found = [each for each, name in code if name == about]
        if not found and (longest := max((name for _each, name in code if about.startswith(f"{name}_")), key=len, default="")):
            found = [each for each, name in code if name == longest]
    sources = [each for each in found if pathlib.PurePosixPath(each).suffix.lower() not in _HEADERS]
    return sorted(sources or found, key=lambda each: (-_shared(path, each), each))


def importers(root: pathlib.Path, path: str, files: Iterable[str]) -> list[str]:
    """The tests with a line that imports it, the closest folder first. Reads them: not for the UI thread."""
    stem = pathlib.PurePosixPath(path).stem
    tests = [each for each in files if each != path and each.lower().endswith(_kin_of(path)) and subject_of(each) is not None]
    names = re.compile((_IMPORT % re.escape(stem)).encode(), re.MULTILINE)
    return sorted((each for each in tests[:_MOST_TESTS] if names.search(_read(root / each))), key=lambda each: (-_shared(path, each), each))


def _read(path: pathlib.Path) -> bytes:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False)
    except (OSError, ValueError):
        return b""


def _kin_of(path: str) -> tuple[str, ...]:
    """How the names of files of its language end."""
    suffix = pathlib.PurePosixPath(path).suffix.lower()
    return tuple(next((family for family in _FAMILIES if suffix in family), {suffix} - {""}))


def _plain(name: str) -> str:
    """`HttpClient`, `http-client` and `http_client` are one."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[-. ]", "_", name).strip("_").lower()


def _shared(one: str, other: str) -> int:
    return len(set(pathlib.PurePosixPath(one).parts[:-1]) & set(pathlib.PurePosixPath(other).parts[:-1]))
