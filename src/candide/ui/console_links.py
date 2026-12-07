"""Links in console output: `file:line[:col]` text that opens the file at that place."""

import pathlib
import re
from collections.abc import Callable

from candide.plugins.compiler_output import COMPILER_LINE, resolve, shown

Link = tuple[int, int, str]  # start, end (str indexes into the line), "path:line:col" 0-based

_TRACEBACK = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)')
_PYTEST = re.compile(r"^(?P<file>[^\s:]+\.py):(?P<line>\d+): ")
_GENERIC = re.compile(r"(?P<file>[\w./-]+\.\w+):(?P<line>\d+)(?::(?P<col>\d+))?")

# Tried in this order; a later match overlapping an earlier link is dropped.
_FINDERS = [COMPILER_LINE, _TRACEBACK, _PYTEST, _GENERIC]


def _span(pattern: re.Pattern, match: re.Match) -> tuple[int, int]:
    start = match.start("file") - (1 if pattern is _TRACEBACK else 0)
    last = "col" if match.groupdict().get("col") else "line"
    return start, match.end(last)


def _target(match: re.Match, path: str) -> str:
    column = max(int(match.groupdict().get("col") or 1) - 1, 0) if match.re is not _TRACEBACK else 0
    return f"{path}:{int(match['line']) - 1}:{column}"


def _existing_path(
    file: str,
    bases: list[pathlib.Path],
    root: pathlib.Path,
    exists: Callable[[pathlib.Path], bool],
) -> str | None:
    candidates = (resolve(file, base) for base in bases)
    found = next((c for c in candidates if exists(pathlib.Path(c))), None)
    return None if found is None else shown(found, root)


def _overlaps(span: tuple[int, int], links: list[Link]) -> bool:
    return any(span[0] < end and start < span[1] for start, end, _ in links)


def find_links(
    text: str,
    bases: list[pathlib.Path],
    root: pathlib.Path,
    exists: Callable[[pathlib.Path], bool] = pathlib.Path.is_file,
) -> list[Link]:
    links: list[Link] = []
    for pattern in _FINDERS:
        for match in pattern.finditer(text):
            span = _span(pattern, match)
            path = None if _overlaps(span, links) else _existing_path(match["file"], bases, root, exists)
            if path is not None:
                links.append((*span, _target(match, path)))
    return sorted(links)
