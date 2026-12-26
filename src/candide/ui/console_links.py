"""Links in console output: `file:line[:col]` text that opens the file at that place."""

import os
import pathlib
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.workspace import is_network_path
from candide.plugins.compiler_output import COMPILER_LINE, MSVC_LINE, resolve, shown

Link = tuple[int, int, str]  # start, end (str indexes into the line), "path:line:col" 0-based


@dataclass(frozen=True)
class Finder:
    pattern: re.Pattern
    include_quote: bool = False  # the link starts at the quote opening the file name
    has_column: bool = True


# The lookbehind keeps a match to token starts: without it, a long line of path characters is
# retried from every position and the scan goes quadratic.
_FINDERS = [
    Finder(COMPILER_LINE),
    Finder(MSVC_LINE),
    Finder(re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)'), include_quote=True, has_column=False),
    Finder(re.compile(r"^(?P<file>[^\s:]+\.py):(?P<line>\d+): "), has_column=False),
    Finder(re.compile(r"(?<![\w./-])(?P<file>(?:~/)?[\w./-]+\.\w+):(?P<line>\d+)(?::(?P<col>\d+))?")),
]


def _span(finder: Finder, match: re.Match) -> tuple[int, int]:
    start = match.start("file") - finder.include_quote
    last = "col" if finder.has_column and match["col"] else "line"
    return start, match.end(last)


def _target(finder: Finder, match: re.Match, path: str) -> str:
    column = max(int(match["col"] or 1) - 1, 0) if finder.has_column else 0
    return f"{path}:{int(match['line']) - 1}:{column}"


def _is_file(exists: Callable[[pathlib.Path], bool], path: pathlib.Path) -> bool:
    try:
        return exists(path)
    except OSError:  # e.g. ENAMETOOLONG on a name that is not a path at all
        return False


def _existing_path(
    file: str,
    bases: list[pathlib.Path],
    root: pathlib.Path,
    exists: Callable[[pathlib.Path], bool],
) -> str | None:
    if is_network_path(file):
        return None
    named = os.path.expanduser(file) if file.startswith("~/") else file  # as IPython writes those of the user's folder
    candidates = (resolve(named, base) for base in bases)
    found = next((c for c in candidates if _is_file(exists, pathlib.Path(c))), None)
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
    for finder in _FINDERS:
        for match in finder.pattern.finditer(text):
            span = _span(finder, match)
            path = None if _overlaps(span, links) else _existing_path(match["file"], bases, root, exists)
            if path is not None:
                links.append((*span, _target(finder, match, path)))
    return sorted(links)


def file_url_target(
    url: str,
    root: pathlib.Path,
    exists: Callable[[pathlib.Path], bool] = pathlib.Path.is_file,
) -> str | None:
    """The link target for a `file://` URL that names an existing file, else None."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost") or is_network_path(urllib.parse.unquote(parsed.path)):
        return None
    path = _existing_path(urllib.request.url2pathname(parsed.path), [root], root, exists)
    return None if path is None else f"{path}:0:0"
