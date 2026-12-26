"""How a structure of C or C++ lies in memory: where each field starts, its size, and what is lost between two. clangd says it of each
field, for the machine the project is built for."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import NamedTuple

from candide.core.code_model import CodeModel, Symbol

_KINDS = ("struct", "class")  # a union is one of these for clangd
_SECONDS = 15.0
_MOST_FIELDS = 400
_AMOUNT = re.compile(r"(\d+) (byte|bit)s?")
_SIZE = re.compile(r"^Size: ([^(,]+)(?:\(\+([^)]+) padding\))?(?:, alignment (.+))?$", re.M)
_OFFSET = re.compile(r"^Offset: (.+)$", re.M)
CACHE_LINE = 64


class NoLayout(Exception):
    """Why there is none, for the user."""


class Field(NamedTuple):
    """In bits, but for `aligned`."""

    name: str
    line: int
    at: int | None  # None in a union, and for the fields of one that has no name
    size: int
    lost: int = 0  # after it
    aligned: int = 1


class Layout(NamedTuple):
    name: str
    line: int
    size: int  # in bytes
    aligned: int
    fields: tuple[Field, ...]

    @property
    def lost(self) -> int:
        """Bytes that no field uses, between them or after the last."""
        return sum(field.lost for field in self.fields) // 8

    @property
    def smallest(self) -> int | None:
        """The bytes it would take with the most aligned fields first. None when that cannot be told: a base class, a bit field or a union
        takes room too."""
        starts = [field.at for field in self.fields]
        used = sum(field.size + field.lost for field in self.fields)
        if not starts or starts[0] != 0 or None in starts or any(field.size % 8 for field in self.fields) or used != 8 * self.size:
            return None
        return _rounded(sum(field.size for field in self.fields) // 8, self.aligned)


def _rounded(size: int, to: int) -> int:
    return -(-size // to) * to


def _bits(said: str | None) -> int:
    return sum(int(count) * (8 if unit == "byte" else 1) for count, unit in _AMOUNT.findall(said or ""))


def field_of(name: str, line: int, hover: str) -> Field | None:
    """From what clangd says of it; None when it has no size, as in a template."""
    if (size := _SIZE.search(hover)) is None:
        return None
    at = _OFFSET.search(hover)
    return Field(name, line, _bits(at[1]) if at else None, _bits(size[1]), _bits(size[2]), max(1, _bits(size[3]) // 8))


def structure_at(symbols: Iterable[Symbol], line: int) -> Symbol | None:
    """The innermost that has a name."""
    around = [
        each for each in symbols
        if each.kind in _KINDS and each.extent is not None and each.extent.start.line <= line <= each.extent.end.line and "(" not in each.name
    ]
    return max(around, key=lambda each: (each.extent.start.line, -each.extent.end.line), default=None)


def _nearest(symbols: Iterable[Symbol], name: str, line: int) -> Symbol | None:
    called = [each for each in symbols if each.kind in _KINDS and each.name == name and each.extent is not None]
    return min(called, key=lambda each: abs(each.location.range.start.line - line), default=None)


def layout_at(model: CodeModel, path: str, line: int, name: str = "") -> Layout:
    """Of the structure round the 0-based `line`; of the one called `name` that is the nearest to it, when that is given. Blocks while
    clangd answers: call it from a worker thread."""
    symbols = model.document_symbols_async(path).result(_SECONDS)
    asked = _nearest(symbols, name, line) if name else structure_at(symbols, line)
    if asked is None:
        raise NoLayout("Put the caret in a struct or a class first")
    fields = [each for each in symbols if each.kind == "field" and each.container == asked.name and _is_in(each, asked)][:_MOST_FIELDS]
    answers = [(each, model.hover_async(each.location)) for each in (asked, *fields)]
    (_, own), *said = [(each, field_of(each.name, each.location.range.start.line, _plain(answer.result(_SECONDS)))) for each, answer in answers]
    if own is None:
        raise NoLayout(f"{asked.name} has no size that can be told: it is a template, or its file has errors")
    return Layout(asked.name, own.line, own.size // 8, own.aligned, tuple(field for _, field in said if field is not None))


def _is_in(field: Symbol, structure: Symbol) -> bool:
    return structure.extent.start.line <= field.location.range.start.line <= structure.extent.end.line


def _plain(hover: str | None) -> str:
    """Without the marks of Markdown, and the spaces that end a line in it."""
    return "\n".join(line.strip() for line in re.sub(r"[`*]", "", hover or "").split("\n"))


def summary(layout: Layout) -> str:
    lost = f", {amount(8 * layout.lost)} unused" if layout.lost else ""
    less = f"; {amount(8 * layout.smallest)} with the most aligned fields first" if layout.smallest is not None and layout.smallest < layout.size else ""
    return f"{amount(8 * layout.size)}, aligned on {layout.aligned}{lost}{less}"


def amount(bits: int) -> str:
    whole, rest = divmod(bits, 8)
    said = [f"{count} {unit}{'' if count == 1 else 's'}" for count, unit in ((whole, "byte"), (rest, "bit")) if count]
    return " and ".join(said) or "nothing"


def notes_of(layout: Layout) -> list[tuple[int, str]]:
    """What is said after each line, 0-based: several fields may be on one."""
    notes: dict[int, list[str]] = {layout.line: [summary(layout)]}
    before = 0
    for field in layout.fields:
        cache = field.at // 8 // CACHE_LINE if field.at is not None else before
        notes.setdefault(field.line, []).append(said_of(field) + (f" \u00b7 cache line {cache + 1}" if cache > before else ""))
        before = max(before, cache)
    return [(line, " \u00b7 ".join(said)) for line, said in sorted(notes.items())]


def said_of(field: Field) -> str:
    place = "" if field.at is None else f"at {field.at // 8}{f', bit {field.at % 8}' if field.at % 8 or field.size % 8 else ''}: "
    return f"{place}{amount(field.size)}{f', then {amount(field.lost)} unused' if field.lost else ''}"


def as_text(layout: Layout) -> str:
    return "\n".join([f"{layout.name}: {summary(layout)}", *(f"  {field.name}: {said_of(field)}" for field in layout.fields)])
