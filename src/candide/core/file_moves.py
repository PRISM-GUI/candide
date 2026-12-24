"""A file or a folder that gets another name: what its paths become, and the lines of the C and C++
sources and of the build files that name it. Python's imports are its language server's to change."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import PurePosixPath

from candide.core.code_model import TextEdit
from candide.core.imports import CPP_SUFFIXES, includes
from candide.core.location import Position, Range

_BEFORE_IN_CMAKE = r"(?:(?<![\w./\\}-])|(?<=_SOURCE_DIR\}/))"


def moved(path: str, old: str, new: str) -> str | None:
    """The name of `path` once `old`, a file or a folder, is `new`. None when it stays."""
    if path == old:
        return new
    return new + path[len(old) :] if path.startswith(f"{old}/") else None


def naming_edits(files: Iterable[str], read: Callable[[str], str | None], old: str, new: str) -> list[TextEdit]:
    """`read` gives the text of a file, None when it has none. The files have their names of before."""
    files = list(files)
    going = [path for path in files if moved(path, old, new)]
    headers = _Headers(files, going, old, new)
    return [edit for path in files for edit in _edits_of(path, read, headers)]


def _edits_of(path: str, read: Callable[[str], str | None], headers: _Headers) -> Iterator[TextEdit]:
    name = PurePosixPath(path)
    if name.suffix.lower() in CPP_SUFFIXES:
        find = _include_changes
    elif name.name in _BUILD_FILES:
        find = _build_changes
    else:
        return
    text = read(path)
    if text is None:
        return
    lines = text.split("\n")
    for line, start, end, instead in find(path, text, headers):
        yield TextEdit(path, Range(_at(lines, line, start), _at(lines, line, end)), instead)


def _at(lines: list[str], line: int, column: int) -> Position:
    return Position(line, len(lines[line][:column].encode("utf-16-le")) // 2)


class _Headers:
    """The files of the project and the ones that go, to tell which file an #include means."""

    def __init__(self, files: list[str], going: list[str], old: str, new: str):
        self.old, self.new = old, new
        self._files = set(files)
        self.is_file = old in self._files
        self._by_name: dict[str, list[str]] = {}
        for path in files:
            self._by_name.setdefault(posixpath.basename(path), []).append(path)
        self.names = {posixpath.basename(path) for path in going}

    def after(self, path: str, quote: str, name: str) -> str | None:
        """What an #include of `name` in the file `path` becomes; None when it stays."""
        goes = moved(path, self.old, self.new)
        if goes is None and posixpath.basename(name) not in self.names:
            return None
        beside = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
        if quote == '"' and beside in self._files:
            target = moved(beside, self.old, self.new) or beside
            return self._changed(name, posixpath.relpath(target, posixpath.dirname(goes or path) or "."))
        # simplify: the include folders of the build are not read; an #include that two files could answer is left alone.
        ends = [path for path in self._by_name.get(posixpath.basename(name), ()) if path == name or path.endswith(f"/{name}")]
        target = moved(ends[0], self.old, self.new) if len(ends) == 1 else None
        if target is None:
            return None
        base = ends[0][: len(ends[0]) - len(name)]
        base = base if target.startswith(base) else target[: len(target) - len(name)]
        return self._changed(name, target[len(base) :])

    def _changed(self, name: str, instead: str) -> str | None:
        return instead if instead != posixpath.normpath(name) else None


def _include_changes(path: str, text: str, headers: _Headers) -> Iterator[tuple[int, int, int, str]]:
    lines = text.split("\n")
    for line, quote, name in includes(text):
        instead = headers.after(path, quote, name.replace("\\", "/"))
        if instead is not None:
            start = lines[line].index(name, lines[line].index(quote) + 1)
            yield line, start, start + len(name), instead


def _build_changes(path: str, text: str, headers: _Headers) -> Iterator[tuple[int, int, int, str]]:
    folder = posixpath.dirname(path)
    if folder and not headers.old.startswith(f"{folder}/"):
        return  # it names what is in its folder or below
    old, new = (posixpath.relpath(name, folder or ".") for name in (headers.old, headers.new))
    pattern = _BUILD_FILES[posixpath.basename(path)](re.escape(old), headers.is_file)
    for line, code in enumerate(text.split("\n")):
        for match in pattern.finditer(code):
            yield line, match.start("name"), match.end("name"), new


def _in_meson(name: str, _is_file: bool) -> re.Pattern:
    return re.compile(rf"(?<=')(?P<name>{name})(?=['/])")


def _in_cmake(name: str, is_file: bool) -> re.Pattern:
    if is_file:
        return re.compile(rf"{_BEFORE_IN_CMAKE}(?P<name>{name})(?![\w./-])")
    # A folder's bare name could be any word: it counts in a path and in add_subdirectory.
    return re.compile(rf"(?:{_BEFORE_IN_CMAKE}(?=[\w./-]+/)|(?<=add_subdirectory\())(?P<name>{name})(?=[/\s)])", re.IGNORECASE)


_BUILD_FILES: dict[str, Callable[[str, bool], re.Pattern]] = {
    "meson.build": _in_meson,
    "CMakeLists.txt": _in_cmake,
}
