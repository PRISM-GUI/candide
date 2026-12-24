"""How a file is indented: as the project's .editorconfig says, else as the file already is, else as the user wants."""

from __future__ import annotations

import fnmatch
import pathlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from candide.core.edits import indentation_found
from candide.core.files import read_regular

_MAX_BYTES = 64 * 1024
_LONGEST_PATTERN = 1024
_MOST_NAMES = 200  # that a pattern's {a,b} may stand for
_WITH_TABS = ("Makefile", "makefile", "GNUmakefile", "*.mk", "*.go", "go.mod", ".gitmodules")
_WIDTHS = range(1, 17)
_BRACES = re.compile(r"\{([^{}]*)\}")
_NUMBERS = re.compile(r"([+-]?\d{1,9})\.\.([+-]?\d{1,9})")
_UNSET = "unset"  # as if no file had said anything


@dataclass(frozen=True)
class Indent:
    width: int = 4
    tabs: bool = False


def indent_of(root: pathlib.Path, path: str, text: str, width: int) -> Indent:
    """`path` from the project's folder; `width` is the user's, for a file that does not say."""
    said = editorconfig(root, path)
    found = indentation_found(text)
    name = pathlib.PurePosixPath(path).name
    by_name = any(fnmatch.fnmatchcase(name, pattern) for pattern in _WITH_TABS)
    tabs = said.get("indent_style", "tab" if (not found[1] if found else by_name) else "space") == "tab"
    size = said.get("indent_size", "")
    if tabs:
        return Indent(_width(said.get("tab_width", size)) or width, True)
    asked = _width(said.get("tab_width", "") if size == "tab" else size)
    return Indent(asked or (found[0] if found and found[1] else width))


def _width(text: str) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and len(text) < 3 and int(text) in _WIDTHS else None


def editorconfig(root: pathlib.Path, path: str) -> dict[str, str]:
    """What the .editorconfig files say of `path`, from its folder up to the project's: the nearest one wins."""
    said: dict[str, str] = {}
    folder = pathlib.PurePosixPath(path).parent
    for above in (folder, *folder.parents):
        try:
            text = read_regular(root / above / ".editorconfig", _MAX_BYTES, allow_symlink=False).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        is_top, sections = _parsed(text)
        inside = pathlib.PurePosixPath(path).relative_to(above).as_posix()
        here = {key: value for pattern, values in sections if matches(pattern, inside) for key, value in values.items()}
        said = {**here, **said}
        if is_top:
            break
    return {key: value for key, value in said.items() if value != _UNSET}


def _parsed(text: str) -> tuple[bool, list[tuple[str, dict[str, str]]]]:
    """Whether it says `root = true`, and its sections in order."""
    top: dict[str, str] = {}
    sections: list[tuple[str, dict[str, str]]] = []
    for line in map(str.strip, text.splitlines()):
        if line.startswith("[") and line.endswith("]"):
            sections.append((line[1:-1], {}))
        elif "=" in line and line[0] not in "#;":
            key, _, value = line.partition("=")
            (sections[-1][1] if sections else top)[key.strip().lower()] = value.strip().lower()
    return top.get("root") == "true", sections


def matches(pattern: str, path: str) -> bool:
    """A section's pattern: one without a slash is a name in any folder."""
    if "/" not in pattern:
        path = path.rpartition("/")[2]
    names = _expanded(pattern.removeprefix("/"))
    return any(_same(name.split("/"), path.split("/")) for name in names)


def _same(pattern: list[str], path: list[str]) -> bool:
    """Folder by folder; `**` stands for any number of them. simplify: `a**b` within one name is a `*`."""
    reached = {0}  # how many of the path's parts what was read of the pattern may stand for
    for part in pattern:
        if part == "**":
            reached = set(range(min(reached), len(path) + 1)) if reached else reached
        else:
            reached = {at + 1 for at in reached if at < len(path) and fnmatch.fnmatchcase(path[at], part)}
    return len(path) in reached


def _expanded(pattern: str) -> list[str]:
    """`*.{js,py}` -> `*.js`, `*.py`; `v{1..3}` -> `v1`, `v2`, `v3`. A pattern too long, or that stands for too many names, stands for none."""
    if len(pattern) > _LONGEST_PATTERN:
        return []
    names = [pattern]
    while any(_BRACES.search(name) for name in names):
        found = [(name, braces, _choices(braces[1]) if braces else [""]) for name in names for braces in [_BRACES.search(name)]]
        if sum(len(choices) for _name, _braces, choices in found) > _MOST_NAMES:
            return []
        names = [
            f"{name[: braces.start()]}{choice}{name[braces.end() :]}" if braces else name
            for name, braces, choices in found
            for choice in choices
        ]
    return names


def _choices(inside: str) -> Sequence[object]:
    """What stands between two braces: names, or the numbers from one to another."""
    if numbers := _NUMBERS.fullmatch(inside):
        first, last = sorted(map(int, numbers.groups()))
        return range(first, last + 1)
    return inside.split(",")
