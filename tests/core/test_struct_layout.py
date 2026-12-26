"""How a structure lies in memory, from what clangd 22 says of its fields."""

import pytest

from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range
from candide.core.struct_layout import Field, Layout, amount, field_of, notes_of, structure_at, summary


@pytest.mark.parametrize("hover, field", [
    ("field side\n\nType: char\n\nOffset: 12 bytes\n\nSize: 1 byte (+3 bytes padding), alignment 1 byte\n\npublic: char side", Field("x", 4, 96, 8, 24, 1)),
    ("Offset: 24 bytes and 1 bit\n\nSize: 1 bit (+30 bits padding), alignment 1 byte", Field("x", 4, 193, 1, 30, 1)),
    ("struct Order\n\nSize: 104 bytes, alignment 8 bytes\n\nstruct Order : Base {}", Field("x", 4, None, 832, 0, 8)),
    ("Offset: 8 bytes\nSize: 4 bytes", Field("x", 4, 64, 32, 0, 1)),
    ("field value\n\nType: T\n\npublic: T value", None),
], ids=["lost", "bits", "whole", "older", "template"])
def test_what_clangd_says_of_one(hover, field):
    assert field_of("x", 4, hover) == field


def _layout(size, aligned, *fields):
    return Layout("S", 0, size, aligned, tuple(Field(name, line, at and at * 8 if at else at, size * 8, lost * 8, on) for line, (name, at, size, lost, on) in enumerate(fields, 1)))


def test_the_bytes_lost_and_the_size_of_a_better_order():
    layout = _layout(24, 8, ("a", 0, 1, 7, 1), ("b", 8, 8, 0, 8), ("c", 16, 1, 7, 1))
    assert (layout.lost, layout.smallest) == (14, 16)
    assert summary(layout) == "24 bytes, aligned on 8, 14 bytes unused; 16 bytes with the most aligned fields first"
    assert notes_of(layout)[1:] == [(1, "at 0: 1 byte, then 7 bytes unused"), (2, "at 8: 8 bytes"), (3, "at 16: 1 byte, then 7 bytes unused")]


@pytest.mark.parametrize("layout", [
    _layout(16, 8, ("a", 8, 4, 4, 4)),  # something before the first: a base class, a table of virtual functions
    _layout(16, 8, ("a", 0, 4, 4, 4)),  # an unnamed union that is not told
    _layout(8, 4, ("a", None, 8, 0, 4)),
    _layout(0, 1),
], ids=["base", "union", "in a union", "empty"])
def test_a_better_order_is_not_said_when_it_cannot_be_known(layout):
    assert layout.smallest is None and "first" not in summary(layout)


def test_where_a_cache_line_starts_and_several_fields_of_one_line():
    fields = (Field("a", 1, 0, 60 * 8), Field("b", 2, 60 * 8, 32), Field("c", 2, 64 * 8, 32), Field("d", 3, 68 * 8, 32))
    assert notes_of(Layout("S", 0, 72, 4, fields))[1:] == [(1, "at 0: 60 bytes"), (2, "at 60: 4 bytes \u00b7 at 64: 4 bytes \u00b7 cache line 2"), (3, "at 68: 4 bytes")]


def test_amounts():
    assert [amount(bits) for bits in (0, 1, 8, 25, 160)] == ["nothing", "1 bit", "1 byte", "3 bytes and 1 bit", "20 bytes"]


def _symbol(name, first, last, kind="class"):
    return Symbol(name, kind, Location("a.cpp", Range(Position(first, 7), Position(first, 8))), "", Range(Position(first, 0), Position(last, 1)))


def test_the_innermost_structure_with_a_name():
    symbols = [_symbol("Out", 0, 20), _symbol("In", 5, 9), _symbol("(anonymous union)", 6, 7), _symbol("f", 5, 6, "function")]
    assert [found and found.name for found in (structure_at(symbols, line) for line in (6, 12, 30))] == ["In", "Out", None]
