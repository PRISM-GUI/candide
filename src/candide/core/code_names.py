"""Where a project says what a widget shows: from "Lab::rate" or "Lab.rate", as PRISM names it, to the line of the member in its
class. By the text of the files, so that it works before any language server has read them."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import NamedTuple

SOURCES = (".py", ".cpp", ".hpp", ".h", ".cc", ".cxx", ".hh", ".hxx", ".cppm", ".ixx")
_NAME = re.compile(r"([A-Za-z_]\w*)(?:(?:::|\.)([A-Za-z_]\w*))?")
_INDENT = re.compile(r"[ \t]*")


class Place(NamedTuple):
    path: str
    line: int  # from 0
    column: int


def place_of(name: str, paths: Iterable[str], read: Callable[[str], str | None]) -> Place | None:
    """The member's line in the first of `paths` whose class of that name has it; else the class; None when there is none."""
    if (parts := _NAME.fullmatch(name)) is None:
        return None
    owner, member = parts.groups()
    of_class = None
    for path in paths:
        text = read(path) if path.endswith(SOURCES) else None
        if text is None or owner not in text:
            continue
        for found in _class_of(owner, path).finditer(text):
            if member and (at := _member(text, found.end(), member, path)) is not None:
                return _place(path, text, at)
            of_class = of_class or _place(path, text, found.start(1))
    return of_class


def _class_of(owner: str, path: str) -> re.Pattern[str]:
    if path.endswith(".py"):
        return re.compile(rf"^[ \t]*class[ \t]+({owner})\b", re.MULTILINE)
    return re.compile(rf"^[^\n/;]*\b(?:class|struct)[ \t]+(?:[A-Z_]+[ \t]+)?({owner})\b(?=[^;{{]{{0,200}}\{{)", re.MULTILINE)


def _member(text: str, start: int, member: str, path: str) -> int | None:
    """Where the member is declared in the class whose head ends at `start`."""
    body = _body_of_python(text, start) if path.endswith(".py") else _body_of_cpp(text, start)
    declared = rf"^[ \t]*({member})[ \t]*[:=]" if path.endswith(".py") else rf"^[^\n(/]*[\w>\]&*][ \t&*]{{1,20}}({member})[ \t]*(?:[;={{\[,:]|$)"
    found = re.compile(declared, re.MULTILINE).search(text, *body)
    return found.start(1) if found else None


def _body_of_python(text: str, start: int) -> tuple[int, int]:
    """The lines after the head that are further in than it, blank ones aside."""
    head = text.rfind("\n", 0, start) + 1
    depth = len(_INDENT.match(text, head)[0])
    begin = at = text.find("\n", start) + 1 or len(text)
    while at < len(text):
        indent = _INDENT.match(text, at)
        if text[indent.end() : indent.end() + 1] not in ("\n", "#", ")", "") and len(indent[0]) <= depth:
            break
        at = text.find("\n", at) + 1 or len(text)
    return begin, at


def _body_of_cpp(text: str, start: int) -> tuple[int, int]:
    """What is between its braces. A brace in a string or a comment counts: the class then only seems longer or shorter."""
    begin = text.find("{", start) + 1
    depth = 1
    for brace in re.compile(r"[{}]").finditer(text, begin):
        depth += 1 if brace[0] == "{" else -1
        if depth == 0:
            return begin, brace.start()
    return begin, len(text)


def _place(path: str, text: str, at: int) -> Place:
    return Place(path, text.count("\n", 0, at), at - (text.rfind("\n", 0, at) + 1))
