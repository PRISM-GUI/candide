"""Go to File with a place after the name: the rows of `app.py:42`, of `:42` in the file shown, and of a line
pasted from a compiler or a traceback."""

from __future__ import annotations

import functools
import pathlib

from candide.core.place import Place, files_ending, in_project
from candide.core.workspace import is_network_path
from candide.ui.quick_open import LIMIT, rank

LINE_PREFIX = ":"

Row = tuple[str, object]  # its label, and what choosing it calls


def rows(window, query: str, place: Place) -> list[Row]:
    return _files(window, query, place) if place.path else [_here(window, place)]


def _here(window, place: Place) -> Row:
    document = window._documents.get(window._path)
    if document is None:
        return "No file is open", _nothing
    name = pathlib.PurePath(window._path).name
    if place.line is None:
        return f"A line of {name}, 1 to {document.text.count(chr(10)) + 1}, or line:column", _nothing
    return f"Go to {name}{_after(place)}", functools.partial(_go, window, window._path, place, "")


def _files(window, query: str, place: Place) -> list[Row]:
    workspace = window.core.workspace
    path, files = in_project(workspace.root, place.path), workspace.files()
    found = files_ending(files, path)
    if not found and not is_network_path(path) and pathlib.PurePath(path).is_absolute() and pathlib.Path(path).is_file():
        found = [path]  # of a library, in a traceback
    named = dict.fromkeys([*found, *rank(files, path, window._recent)])
    return [(f"{file}{_after(place)}", functools.partial(_go, window, file, place, query)) for file in list(named)[:LIMIT]]


def _after(place: Place) -> str:
    column = f":{place.column + 1}" if place.column else ""
    return "" if place.line is None else f":{place.line + 1}{column}"


def _go(window, path: str, place: Place, said: str) -> None:
    here = window._here()
    if here is not None:
        window._jumps.jumped(here)
    if place.line is None:
        window._open(path)
    else:
        window._open_link(f"{path}:{place.line}:{place.column}", said)


def _nothing() -> None:
    pass
