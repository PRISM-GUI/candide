"""On a board, what a debugger's expression may be."""

import pytest

from candide.core.breakpoints import Breakpoint
from candide.dap.only_reads import breakpoint_only_reads, only_reads


@pytest.mark.parametrize(
    "expression",
    ["", "x", "x + 1", "$pc", "a.b->c[3]", "*(int*)0x40023800", "x == 3 && y != 4", "x <= 1 || y >= 2", "(unsigned char)x >> 2", "~x & 0xff", "a::b", "- -x", "values@4"],
)
def test_reading(expression):
    assert only_reads(expression)


@pytest.mark.parametrize(
    "expression",
    [
        "x = 1", "x += 1", "x <<= 1", "x >>= 1", "x ^= 1", "x++", "--x", "x := 1", "a <= b = 1", "$r5 = 9", "f()", "f (1)", "(f)(1)", "(*f)(1)", "table[0](1)",
        '$_shell("true")', "$_shell ('t')", '"text"', "`true`", "x; y", "a \\ b", "#x", "{int} 3", "x\nshell ls", "x\rshell ls",
    ],
)
def test_anything_else(expression):
    assert not only_reads(expression)


@pytest.mark.parametrize(
    ("fields", "allowed"),
    [
        ({}, True), ({"condition": "x > 3", "hit_condition": "12"}, True), ({"log_message": "f(1) = {x} and {y + 1}"}, True),
        ({"condition": "x = 3"}, False), ({"hit_condition": "x"}, False), ({"hit_condition": ">= 3"}, False), ({"log_message": "{x} {f(1)}"}, False),
    ],
)
def test_a_breakpoints_own(fields, allowed):
    assert breakpoint_only_reads(Breakpoint(id=1, **fields)) is allowed
