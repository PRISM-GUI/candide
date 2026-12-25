"""The code of a notebook's cells as one file, for a language server: cells know the names of those above them."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable
from typing import NamedTuple

from candide.core.code_model import TextEdit
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.notebook import is_notebook, source_of


# Right in a file, wrong in a cell: its last value shows, IPython gives these names, and takes await at the top.
_OF_FILES_ONLY = {"reportUnusedExpression", "reportUnusedCallResult", "B018", "E402", "F704"}
_GIVEN = re.compile(r"""["'`](display|get_ipython|await)["'`]""")


_CODE = ".cells.py"


def code_name(path: str) -> str:
    """What language servers know the code of an open notebook as. No such file is there."""
    return f"{path}{_CODE}"


def notebook_of(name: str) -> str | None:
    """Of such a name; None for any other."""
    path = name.removesuffix(_CODE)
    return path if path != name and is_notebook(path) else None


class Code(NamedTuple):
    text: str
    first_lines: dict[int, int]  # of each code cell, by its identity


def code_of(cells: Iterable[dict]) -> Code:
    parts: list[str] = []
    first_lines: dict[int, int] = {}
    line = 0
    for cell in cells:
        if cell["cell_type"] == "code":
            first_lines[id(cell)] = line
            parts.append(_python_of(source_of(cell)))
            line += parts[-1].count("\n") + 1
    return Code("\n".join(parts) + "\n", first_lines)


def _python_of(source: str) -> str:
    """IPython's own lines as comments, each letter at its place; a cell in another language (%%bash) has none."""
    if source.lstrip().startswith("%%"):
        return "\n" * source.count("\n")
    return "\n".join(map(_without_magic, source.split("\n")))


def _without_magic(line: str) -> str:
    code = line.lstrip()
    if not code.startswith(("%", "!", "?")):
        return line
    return f"{line[: len(line) - len(code)]}#{code[1:]}"


def edits_in_cells(edits: Iterable[TextEdit], first_lines: dict[int, int]) -> dict[int, list[TextEdit]]:
    """What a server changes in the code, by the cell's identity, each with its lines counted in the cell."""
    out: dict[int, list[TextEdit]] = {}
    for edit in edits:
        if (cell := _cell_of(edit.range, first_lines)) is not None:
            out.setdefault(cell, []).append(dataclasses.replace(edit, range=_up(edit.range, first_lines[cell])))
    return out


def ipython_lines(cells: Iterable[dict], word: str) -> int:
    """How many lines that Python does not read (`%time f()`) have the word."""
    named = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)")
    code = [(source_of(cell), _python_of(source_of(cell))) for cell in cells if cell["cell_type"] == "code"]
    lines = [both for source, python in code for both in zip(source.split("\n"), python.split("\n"))]
    return sum(source != python and named.search(source) is not None for source, python in lines)


def _cell_of(at: Range, first_lines: dict[int, int]) -> int | None:
    return max((cell for cell, first in first_lines.items() if first <= at.start.line), key=first_lines.get, default=None)


def problems_in_cells(problems: Iterable[Fact], first_lines: dict[int, int]) -> dict[int, list[Fact]]:
    """What the server says of the code, by the cell's identity, each with its lines counted in the cell."""
    out: dict[int, list[Fact]] = {cell: [] for cell in first_lines}
    for problem in problems:
        at = problem.location.range
        cell = _cell_of(at, first_lines)
        if cell is not None and not _is_fine_in_a_cell(problem):
            out[cell].append(dataclasses.replace(problem, location=Location(problem.location.path, _up(at, first_lines[cell]))))
    return out


def _is_fine_in_a_cell(problem: Fact) -> bool:
    return (problem.data or {}).get("code") in _OF_FILES_ONLY or _GIVEN.search(problem.message) is not None


def _up(at: Range, lines: int) -> Range:
    return Range(Position(at.start.line - lines, at.start.character), Position(at.end.line - lines, at.end.character))
