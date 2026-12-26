"""What a LaTeX command takes between its braces, offered as one writes it when no language server does: labels, keys of the bibliography, files."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from typing import NamedTuple

_TYPED = re.compile(r"\\([A-Za-z]+)\*?\s*(?:\[[^\]]*\]\s*)*\{([^{}]*)$")
_COMMENT = re.compile(r"(?<!\\)%.*")
_LABEL = re.compile(r"\\label\s*\{([^{}\n]+)\}|\blabel\s*=\s*\{?([^{},\]\n]+)")
_ENTRY = re.compile(r"^[ \t]*@(?!(?:comment|preamble|string)\b)(\w+)\s*[{(]\s*([^\s,{}()=]+)\s*,", re.IGNORECASE | re.MULTILINE)
_TITLE = re.compile(r"\btitle\s*=\s*[{\"]+([^\n]+)", re.IGNORECASE)
_REFERS = re.compile(r"(?:eq|auto|page|name|c|C|v|V|sub|full)?ref")
_CITES = re.compile(r"[A-Za-z]*[cC]ite[A-Za-z]*")
_FILES = {"input": (".tex",), "include": (".tex",), "subfile": (".tex",), "bibliography": (".bib",), "addbibresource": (".bib",), "includegraphics": (".pdf", ".png", ".jpg", ".jpeg", ".eps")}
_BARE = {"input", "include", "subfile", "bibliography"}  # named without their ending
_MOST = 2000


class Name(NamedTuple):
    text: str
    about: str = ""


def offered(path: str, before: str, files: Iterable[str], text_of: Callable[[str], str | None]) -> tuple[list[Name], int]:
    """The names that may come with `before` on the line up to the caret, and how many of its last bytes they replace."""
    if (found := _TYPED.search(_COMMENT.sub("", before))) is None or not before.endswith(found[2]):
        return [], 0
    command, typed = found[1], found[2].rpartition(",")[2].lstrip()
    names: Iterable[Name] = ()
    if _REFERS.fullmatch(command):
        names = _named_in(files, ".tex", text_of, _labels)
    elif _CITES.fullmatch(command):
        names = _named_in(files, ".bib", text_of, _entries)
    elif command in _FILES:
        names = _files(command, path, files)
    return list(dict.fromkeys(names))[:_MOST], len(typed.encode())


def _named_in(files: Iterable[str], ending: str, text_of: Callable[[str], str | None], names: Callable[[str], Iterator[Name]]) -> Iterator[Name]:
    return (name for file in files if file.endswith(ending) for name in names(text_of(file) or ""))


def _labels(text: str) -> Iterator[Name]:
    for number, line in enumerate(text.split("\n"), 1):
        for found in _LABEL.finditer(_COMMENT.sub("", line)):
            yield Name((found[1] or found[2]).strip(), f"line {number}")


def _entries(text: str) -> Iterator[Name]:
    found = list(_ENTRY.finditer(text))
    for entry, after in zip(found, [*found[1:], None]):
        title = _TITLE.search(text, entry.end(), after.start() if after else len(text))
        yield Name(entry[2], title[1].rstrip(' ,}"').replace("{", "").replace("}", "")[:120] if title else entry[1])


def _files(command: str, path: str, files: Iterable[str]) -> Iterator[Name]:
    beside = posixpath.dirname(path) or "."
    for file in sorted(files):
        if file != path and file.lower().endswith(_FILES[command]):
            name = posixpath.relpath(file, beside)
            yield Name(posixpath.splitext(name)[0] if command in _BARE else name)
