"""The text of a Python file with what the parser read in it: lines and bytes as the editor counts them. No window here."""

from __future__ import annotations

import ast
import itertools
import re
from collections.abc import Iterable
from typing import NamedTuple

Place = tuple[int, int]  # the line and the byte in it, from 0
Edit = tuple[Place, Place, str]


class CannotChange(ValueError):
    """And why."""


class Change(NamedTuple):
    edits: list[Edit]  # in the text as it was, none over another
    name: str
    places: list[Place]  # where the name is afterwards; it is made at the first
    note: str = ""  # what is not as before

    @property
    def name_at(self) -> Place:
        return self.places[0]

    def applied(self, text: str) -> str:
        lines = text.encode().split(b"\n")
        starts = [0, *itertools.accumulate(len(line) + 1 for line in lines)]
        data = text.encode()
        for (first, begin), (last, end), new in sorted(self.edits, reverse=True):
            data = data[: starts[first] + begin] + new.encode() + data[starts[last] + end :]
        return data.decode()


def span_of(node: ast.AST) -> tuple[Place, Place]:
    return (node.lineno - 1, node.col_offset), (node.end_lineno - 1, node.end_col_offset)


def parsed(text: str) -> ast.Module:
    """A script's `%matplotlib inline` and `!ls` are read as comments of as many letters."""
    try:
        return ast.parse(text)
    except SyntaxError:
        return ast.parse(re.sub(r"(?m)^(\s*)[%!]", r"\1#", text))


def inside_texts(nodes: Iterable[ast.AST]) -> set[int]:
    """The lines that begin inside a string: what is before their words is the string's."""
    texts = [node for each in nodes for node in ast.walk(each) if isinstance(node, (ast.Constant, ast.JoinedStr)) and node.end_lineno > node.lineno]
    return {line for text in texts for line in range(text.lineno, text.end_lineno)}


class Source:
    """Lines and their bytes, as the parser and the editor count them."""

    def __init__(self, text: str):
        self.lines = [line.encode() for line in text.split("\n")]
        try:
            self.tree = parsed(text)
        except (SyntaxError, ValueError, RecursionError) as error:
            raise CannotChange(f"Python cannot read this file: {getattr(error, 'msg', error)}, line {getattr(error, 'lineno', '?')}") from None

    def between(self, begin: Place, end: Place) -> str:
        lines = self.lines[begin[0] : end[0] + 1]
        lines[-1] = lines[-1][: end[1]]
        lines[0] = lines[0][begin[1] :]
        return b"\n".join(lines).decode()

    def trimmed(self, begin: Place, end: Place) -> tuple[Place, Place]:
        """Without the blanks at both ends."""
        begin, end = min(begin, end), max(begin, end)
        while begin < end and not self.lines[begin[0]][begin[1] :].strip():
            begin = (begin[0] + 1, 0)
        while begin < end and not self.lines[end[0]][: end[1]].strip():
            end = (end[0] - 1, len(self.lines[end[0] - 1]))
        if begin >= end:
            return begin, begin
        begins, ends = self.lines[begin[0]][begin[1] :], self.lines[end[0]][: end[1]]
        return (begin[0], begin[1] + len(begins) - len(begins.lstrip())), (end[0], len(ends.rstrip()))

    def start_of(self, statement: ast.stmt) -> Place:
        """With the decorators above it, which begin one byte after their @."""
        decorators = getattr(statement, "decorator_list", [])
        return min([span_of(statement)[0], *((span_of(each)[0][0], span_of(statement)[0][1]) for each in decorators)])

    def is_elif(self, statement: ast.stmt) -> bool:
        line, byte = span_of(statement)[0]
        return isinstance(statement, ast.If) and self.lines[line][byte:].startswith(b"elif")

    def margin(self, statement: ast.stmt) -> str:
        line, indent = span_of(statement)[0]
        return self.lines[line][:indent].decode()

    def above_comments(self, line: int) -> int:
        """The comments right above a statement are about it: not those a file begins with, nor the line of a cell."""
        while line > 0 and self.lines[line - 1].startswith(b"#") and not self.lines[line - 1].startswith((b"#!", b"# %%", b"#%%", b"# -*-")):
            line -= 1
        return line
