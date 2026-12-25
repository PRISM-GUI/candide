"""A file or a folder that gets another name: what its paths become, and the lines of the C, C++, JavaScript and
TypeScript sources and of the build files that name it. For Python's imports, see `python_moves`."""

from __future__ import annotations

import bisect
import functools
import itertools
import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import PurePosixPath
from typing import NamedTuple

from candide.core.build_paths import Move, Span, cmake_edits, meson_edits
from candide.core.code_model import TextEdit
from candide.core.imports import CPP_SUFFIXES, includes
from candide.core.include_folders import IncludeFolders
from candide.core.js_aliases import JsAliases
from candide.core.js_moves import READERS, alias_ends, imports_changed
from candide.core.location import Position, Range

_MESON_JOINT = r"(?:/|'\s*/\s*')"
_BEFORE_IN_CMAKE = r"(?:(?<![\w./\\}-])|(?<=_SOURCE_DIR\}/))"


def moved(path: str, old: str, new: str) -> str | None:
    """The name of `path` once `old`, a file or a folder, is `new`. None when it stays."""
    if path == old:
        return new
    return new + path[len(old) :] if path.startswith(f"{old}/") else None


class _Place(NamedTuple):
    """A name on a line of a file, and what it becomes; None when only the user can tell."""

    line: int
    start: int
    end: int
    instead: str | None


_NO_FOLDERS = IncludeFolders({}, [])


def naming_edits(
    files: Iterable[str], read: Callable[[str], str | None], old: str, new: str, folders: IncludeFolders = _NO_FOLDERS,
) -> tuple[list[TextEdit], list[str]]:
    """The edits, and the files with a name left to change by hand. `read` gives the text of a file, None
    when it has none. The files, and the build's include `folders`, have their names of before."""
    files = list(files)
    going = [path for path in files if moved(path, old, new)]
    headers = _Headers(files, going, old, new, folders, read)
    edits, left = [], []
    for path in files:
        some, all_done = _edits_of(path, read, headers)
        edits += some
        if not all_done:
            left.append(path)
    return edits, left


def _edits_of(path: str, read: Callable[[str], str | None], headers: _Headers) -> tuple[list[TextEdit], bool]:
    name = PurePosixPath(path)
    if name.suffix.lower() in CPP_SUFFIXES:
        find = _include_changes
    elif name.name in _BUILD_FILES:
        find = _build_changes
    elif name.suffix.lower() in READERS:
        find = _js_changes
    elif path in headers.aliases.configs:
        find = _js_config_changes
    else:
        return [], True
    text = read(path)
    if text is None:
        return [], True
    lines, places = text.split("\n"), list(find(path, text, headers))
    edits = [
        TextEdit(path, Range(_at(lines, line, start), _at(lines, line, end)), instead)
        for line, start, end, instead in places
        if instead is not None
    ]
    return edits, len(edits) == len(places)


def _at(lines: list[str], line: int, column: int) -> Position:
    return Position(line, len(lines[line][:column].encode("utf-16-le")) // 2)


class _Headers:
    """The files of the project and the ones that go, to tell which file an #include means."""

    def __init__(self, files: list[str], going: list[str], old: str, new: str, folders: IncludeFolders, read: Callable[[str], str | None]):
        self.old, self.new, self._going, self._folders = old, new, going, folders
        self.files = set(files)
        self.is_file = old in self.files
        self.aliases = JsAliases(self.files, read, self.move)
        self._by_name: dict[str, list[str]] = {}
        for path in files:
            self._by_name.setdefault(posixpath.basename(path), []).append(path)
        self.names = {posixpath.basename(path) for path in going}

    def after(self, path: str, quote: str, name: str) -> list[str | None]:
        """What an #include of `name` in the file `path` becomes: nothing when it stays, None when several
        headers could answer and one of them goes."""
        goes = moved(path, self.old, self.new)
        if goes is None and posixpath.basename(name) not in self.names:
            return []
        beside = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
        if quote == '"' and beside in self.files:
            target = moved(beside, self.old, self.new) or beside
            return self._changed(name, posixpath.relpath(target, posixpath.dirname(goes or path) or "."))
        if answers := self._in_folders(path, name):
            return self._from_folder(path, name, answers)
        # The build does not say: one that two files could answer is the user's.
        ends = [path for path in self._by_name.get(posixpath.basename(name), ()) if path == name or path.endswith(f"/{name}")]
        targets = [moved(path, self.old, self.new) for path in ends]
        if not any(targets):
            return []
        if len(ends) > 1:
            return [None]
        base = ends[0][: len(ends[0]) - len(name)]
        base = base if targets[0].startswith(base) else targets[0][: len(targets[0]) - len(name)]
        return self._changed(name, targets[0][len(base) :])

    @functools.cached_property
    def alias_ends(self) -> set[str]:
        return alias_ends(self._going)

    def move(self, path: str) -> str | None:
        return moved(path, self.old, self.new)

    def _in_folders(self, path: str, name: str) -> list[str]:
        """The headers the build's folders give `name`: the first one, or for a file no command compiles, all it could be."""
        found = [answer for folder in self._folders.of(path) if (answer := posixpath.normpath(posixpath.join(folder, name))) in self.files]
        return found[:1] if path in self._folders.by_file else list(dict.fromkeys(found))

    def _from_folder(self, path: str, name: str, answers: list[str]) -> list[str | None]:
        """Of `answers`, one goes, or none does; its new name is said from the deepest folder that has it."""
        targets = [moved(answer, self.old, self.new) for answer in answers]
        if not any(targets):
            return []
        folders = {moved(folder, self.old, self.new) or folder for folder in self._folders.of(path)}
        above = [folder for folder in folders if folder == "." or targets[0] and targets[0].startswith(f"{folder}/")]
        if len(answers) > 1 or not above:
            return [None]
        same = moved(answers[0].removesuffix(f"/{name}"), self.old, self.new) or answers[0].removesuffix(f"/{name}")
        folder = same if same in above else max(above, key=len)
        return self._changed(name, posixpath.relpath(targets[0], folder))

    def _changed(self, name: str, instead: str) -> list[str | None]:
        return [instead] if instead != posixpath.normpath(name) else []


def _include_changes(path: str, text: str, headers: _Headers) -> Iterator[_Place]:
    lines = text.split("\n")
    for line, quote, name in includes(text):
        for instead in headers.after(path, quote, name.replace("\\", "/")):
            start = lines[line].index(name, lines[line].index(quote) + 1)
            yield _Place(line, start, start + len(name), instead)


def _js_changes(path: str, text: str, headers: _Headers) -> Iterator[_Place]:
    starts = _line_starts(text)
    for start, end, instead in imports_changed(path, text, headers.files, headers.alias_ends, headers.move, headers.aliases):
        yield _placed(starts, start, end, instead)


def _js_config_changes(path: str, text: str, headers: _Headers) -> Iterator[_Place]:
    starts = _line_starts(text)
    for start, end, instead in headers.aliases.config_changes(path, text):
        yield _placed(starts, start, end, instead)


def _line_starts(text: str) -> list[int]:
    return [0, *(match.end() for match in re.finditer("\n", text))]


def _placed(starts: list[int], start: int, end: int, instead: str | None) -> _Place:
    line = bisect.bisect_right(starts, start) - 1
    return _Place(line, start - starts[line], end - starts[line], instead)


def _build_changes(path: str, text: str, headers: _Headers) -> Iterator[_Place]:
    folder = posixpath.dirname(path)
    if folder and not headers.old.startswith(f"{folder}/"):
        return  # it names what is in its folder or below
    old, new = (posixpath.relpath(name, folder or ".") for name in (headers.old, headers.new))
    build_file = _BUILD_FILES[posixpath.basename(path)]
    pattern, joint = build_file.pattern(old, headers.is_file), re.compile(build_file.joint)
    starts = _line_starts(text)
    found: list[tuple[int, int]] = []
    for line, code in enumerate(text.split("\n")):
        for match in pattern.finditer(code):
            found.append((starts[line] + match.start("name"), starts[line] + match.end("name")))
            yield _Place(line, match.start("name"), match.end("name"), _joined_alike(match["name"], new, joint))
    edits, all_done = build_file.followed(text, lambda name: moved(name, old, new), not folder)
    for (start, end), instead in edits.items():
        if not any(start < last and first < end for first, last in found):
            yield _placed(starts, start, end, instead)
    if not all_done:
        yield _Place(0, 0, 0, None)
    # simplify: only a file's own name is looked for, and a file that names it both ways is not said.
    name = posixpath.basename(old)
    if not found and not edits and all_done and headers.is_file and posixpath.join(folder, name) not in headers.files:
        if match := build_file.in_parts(name).search(text):
            yield _Place(text.count("\n", 0, match.start()), 0, 0, None)


def _joined_alike(before: str, new: str, joint: re.Pattern) -> str:
    """`new` with what holds the parts of `before` together (`src' / 'a.cpp`), when it has as many."""
    joints, parts = joint.findall(before), new.split("/")
    if len(joints) != len(parts) - 1:
        return new
    return "".join(itertools.chain.from_iterable(zip(parts, [*joints, ""])))


class _BuildFile(NamedTuple):
    pattern: Callable[[str, bool], re.Pattern]
    joint: str  # what can hold two parts of a path together
    in_parts: Callable[[str], re.Pattern]  # what may be a source whose path is put together
    followed: Callable[[str, Move, bool], tuple[dict[Span, str], bool]]  # the paths its simple variables put together


def _in_meson(name: str, _is_file: bool) -> re.Pattern:
    return re.compile(rf"(?<=')(?P<name>{_MESON_JOINT.join(map(re.escape, name.split('/')))})(?=['/])")


def _meson_parts(name: str) -> re.Pattern:
    """`folder / 'a.cpp'`, or 'a' in a loop that adds '.cpp' to it."""
    stem, dot, suffix = name.rpartition(".")
    quoted = rf"^[^#\n]*'{re.escape(name)}'"
    if not stem:
        return re.compile(quoted, re.MULTILINE)
    adds = rf"(?s:(?=.*(?:'|@){re.escape(dot + suffix)}'))"
    return re.compile(rf"{quoted}|\A{adds}(?s:.*)'{re.escape(stem)}'", re.MULTILINE)


def _in_cmake(name: str, is_file: bool) -> re.Pattern:
    name = re.escape(name)
    if is_file:
        return re.compile(rf"{_BEFORE_IN_CMAKE}(?P<name>{name})(?![\w./-])")
    # A folder's bare name could be any word: it counts in a path and in add_subdirectory.
    return re.compile(rf"(?:{_BEFORE_IN_CMAKE}(?=[\w./-]+/)|(?<=add_subdirectory\())(?P<name>{name})(?=[/\s)])", re.IGNORECASE)


def _cmake_parts(name: str) -> re.Pattern:
    """`${folder}/a.cpp`, or `a` in a loop that adds .cpp to it."""
    stem, dot, suffix = name.rpartition(".")
    named = rf"^[^#\n]*(?<![\w.-]){re.escape(name)}(?![\w./-])"
    if not stem:
        return re.compile(named, re.MULTILINE)
    adds = rf"(?s:(?=.*\}}{re.escape(dot + suffix)}(?![\w./-])))"
    return re.compile(rf"{named}|\A{adds}(?s:.*)(?<![\w./-]){re.escape(stem)}(?![\w./-])", re.MULTILINE)


_BUILD_FILES = {
    "meson.build": _BuildFile(_in_meson, _MESON_JOINT, _meson_parts, lambda text, move, _at_top: meson_edits(text, move)),
    "CMakeLists.txt": _BuildFile(_in_cmake, "/", _cmake_parts, cmake_edits),
}
