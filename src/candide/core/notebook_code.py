"""The code of a notebook's cells as one file, for a language server: cells know the names of those above them."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable
from typing import NamedTuple

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.notebook import source_of


# Right in a file, wrong in a cell: its last value shows, IPython gives these names, and takes await at the top.
_OF_FILES_ONLY = {"reportUnusedExpression", "reportUnusedCallResult", "B018", "E402", "F704"}
_GIVEN = re.compile(r"""["'`](display|get_ipython|await)["'`]""")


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


def problems_in_cells(problems: Iterable[Fact], first_lines: dict[int, int]) -> dict[int, list[Fact]]:
    """What the server says of the code, by the cell's identity, each with its lines counted in the cell."""
    out: dict[int, list[Fact]] = {cell: [] for cell in first_lines}
    for problem in problems:
        at = problem.location.range
        cell = max((cell for cell, first in first_lines.items() if first <= at.start.line), key=first_lines.get, default=None)
        if cell is not None and not _is_fine_in_a_cell(problem):
            out[cell].append(dataclasses.replace(problem, location=Location(problem.location.path, _up(at, first_lines[cell]))))
    return out


def _is_fine_in_a_cell(problem: Fact) -> bool:
    return (problem.data or {}).get("code") in _OF_FILES_ONLY or _GIVEN.search(problem.message) is not None


def _up(at: Range, lines: int) -> Range:
    return Range(Position(at.start.line - lines, at.start.character), Position(at.end.line - lines, at.end.character))
