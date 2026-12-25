"""Where a link in a Markdown page of the project leads: the web, a heading, or another file of the project."""

from __future__ import annotations

import pathlib
import posixpath
import re
import urllib.parse
import webbrowser
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from candide.core.files import is_own_file
from candide.core.workspace import names_a_project_file

_LINE = re.compile(r"L(\d+)(?:-L?\d+)?")
_ATX = re.compile(r" {0,3}#{1,6}(?=[ \t]|$)")
_UNDERLINE = re.compile(r" {0,3}(?:=+|-+)[ \t]*$")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_LINK_WORDS = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")


@dataclass(frozen=True)
class Place:
    path: str
    fragment: str = ""


def open_web(target: str) -> bool:
    """Anyone writes in a page: only a web address opens, never a file or a program's own link."""
    if not target.startswith(("https://", "http://")):
        return False
    webbrowser.open(target)
    return True


def place_of(target: str, page: str) -> Place | None:
    """The file of the project a link in `page` names, as GitHub reads it; None for anything else."""
    address, _hash, fragment = target.partition("#")
    if not address:
        return Place(page, fragment)
    if urllib.parse.urlsplit(address).scheme:
        return None
    path = urllib.parse.unquote(address.partition("?")[0])
    from_root = path.startswith("/") and not path.startswith("//")
    path = path[1:] if from_root else posixpath.join(posixpath.dirname(page), path)
    path = posixpath.normpath(path)
    return Place(path, fragment) if names_a_project_file(path) else None


def headings(text: str) -> Iterator[tuple[int, str]]:
    """Each heading's line and words, as they are written."""
    fence, before = "", ""
    for number, line in enumerate(text.split("\n")):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line.strip(" \t" + fence[0]):
                fence = ""
            before = ""
            continue
        if mark:
            fence, before = mark[1], ""
        elif found := _ATX.match(line):
            yield number, _without_closing_marks(line[found.end():])
            before = ""
        elif before.strip() and _UNDERLINE.match(line):
            yield number - 1, before.strip()
            before = ""
        else:
            before = line


def _without_closing_marks(words: str) -> str:
    words = words.strip()
    bare = words.rstrip("#")
    return bare.rstrip() if not bare or bare[-1] in " \t" else words


def slug_of(words: str) -> str:
    """A heading's name in a link, as GitHub makes it: lower case, dashes for spaces, no punctuation."""
    said = _LINK_WORDS.sub(r"\1", words).strip().lower()
    return re.sub(r"[^\w\- ]", "", said).replace(" ", "-")


def heading_line(text: str, name: str) -> int | None:
    """The line of the heading a `#name` link goes to; the second of two alike is `name-1`."""
    wanted, seen = urllib.parse.unquote(name).lower(), {}
    for line, words in headings(text):
        slug = slug_of(words)
        count = seen[slug] = seen.get(slug, -1) + 1
        if wanted == (f"{slug}-{count}" if count else slug):
            return line
    return None


def line_of_fragment(text: str, fragment: str) -> int | None:
    if number := _LINE.fullmatch(fragment):
        return max(0, int(number[1]) - 1)
    return heading_line(text, fragment) if fragment else None


def follow(target: str, page: str, root: pathlib.Path, *, open_file: Callable, go_to: Callable, say: Callable[[str], None]) -> None:
    """Follows a link clicked in `page`: `open_file(path)` opens a tab, `go_to(path, fragment)` goes to a heading or a line of an open one."""
    if open_web(target):
        return
    place = place_of(target, page)
    if place is None or not is_own_file(root, place.path):
        say(f"cannot open {target}: not a web address nor a file of the project")
        return
    if not (root / place.path).is_file():
        say(f"{place.path} is a folder" if (root / place.path).is_dir() else f"{place.path} is gone")
        return
    open_file(place.path)
    if place.fragment:
        go_to(place.path, place.fragment)
