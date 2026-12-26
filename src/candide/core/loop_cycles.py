"""How long the loops of some assembly take, as llvm-mca estimates it: the cycles of a turn, and why not fewer.
https://llvm.org/docs/CommandGuide/llvm-mca.html"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from candide.core.assembly import Function, Row

TURNS = 200  # estimated: the first ones, slower, count for little
_MOST_LOOPS = 200
_MOST_INSTRUCTIONS = 500  # of a loop
_SLOW = 3  # cycles: an instruction that takes fewer is not worth a word
_WAITS = 1.25  # times what its instructions alone need: more, and a turn waits for the one before
_JUMP = re.compile(r"(?:j|b|cb|tb|loop)\w*(?:\.\w+)?\s", re.IGNORECASE)
_LEAVES = re.compile(r"(?:call\w*|blx?|blr|jal|jalr|svc|syscall|ret\w*|bx|jr|pop\s.*pc.*|ud2)\s", re.IGNORECASE)
_WORD = re.compile(r"[\w.$]+")


class Loop(NamedTuple):
    function: int  # which one of those given
    first: int  # its rows: the label jumped back to...
    last: int  # ...and the jump
    rows: tuple[Row, ...]

    @property
    def has_branches(self) -> bool:
        return any(_JUMP.match(f"{row.text} ") for row in self.rows[1:-1] if not row.is_label)


def loops(functions: Iterable[Function]) -> list[Loop]:
    """The innermost ones, which call no function. With a `ret` in it, it is no loop: the compiler put a rare part after the end."""
    return [
        Loop(at, first, last, tuple(function.rows[first:last + 1]))
        for at, function in enumerate(functions) for first, last in _innermost(function.rows) if _is_measured(function.rows[first:last + 1])
    ][:_MOST_LOOPS]


def _innermost(rows: Sequence[Row]) -> list[tuple[int, int]]:
    labels: dict[str, int] = {}
    ends: dict[int, int] = {}  # of a loop with several jumps back, the last
    for at, row in enumerate(rows):
        if row.is_label:
            labels[row.text] = at
        elif _JUMP.match(row.text):
            ends |= {labels[word]: at for word in _WORD.findall(row.text)[1:] if word in labels}
    spans = sorted(ends.items())
    return [one for one in spans if not any(one != other and one[0] <= other[0] and other[1] <= one[1] for other in spans)]


def _is_measured(rows: Sequence[Row]) -> bool:
    return len(rows) <= _MOST_INSTRUCTIONS and not any(_LEAVES.match(f"{row.text} ") for row in rows if not row.is_label)


def written(found: Sequence[Loop], is_arm: bool) -> str:
    """The loops as llvm-mca reads them, each a region that its number names."""
    lines = ["\t.syntax unified", "\t.thumb"] if is_arm else []
    for number, loop in enumerate(found):
        rows = (f"{row.text}:" if row.is_label else f"\t{row.text}" for row in loop.rows)
        lines += [f"# LLVM-MCA-BEGIN {number}", *rows, f"# LLVM-MCA-END {number}"]
    return "\n".join([*lines, ""])


def notes(answer: str, found: Sequence[Loop]) -> tuple[dict[tuple[int, int], str], str]:
    """What to say beside a function's row, and the processor that llvm-mca reckoned with. ValueError: its answer is not understood."""
    try:
        told = json.loads(answer)
        regions = {int(region["Name"]): region for region in told["CodeRegions"] if region["Name"]}
        said = {}
        for number, region in regions.items():
            said |= _of_loop(found[number], region)
        return said, str(told["TargetInfo"]["CPUName"])
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError(f"llvm-mca said something else than expected: {error!r}") from None


def _of_loop(loop: Loop, region: Mapping) -> dict[tuple[int, int], str]:
    instructions = [loop.first + at for at, row in enumerate(loop.rows) if not row.is_label]
    latencies = [each["Latency"] for each in region["InstructionInfoView"]["InstructionList"]]
    if len(latencies) != len(instructions):
        return {}  # a row that is several instructions, or none
    slow = {(loop.function, row): f"{latency} cycles" for row, latency in zip(instructions, latencies) if latency >= _SLOW}
    return {(loop.function, loop.first): _of_turn(region["SummaryView"], loop.has_branches), **slow}


def _of_turn(summary: Mapping, has_branches: bool) -> str:
    cycles, alone = summary["TotalCycles"] / summary["Iterations"], summary["BlockRThroughput"]
    why = (
        f"waits for the turn before (else {_number(alone)})" if cycles > _WAITS * alone and cycles - alone > 0.5
        else "the processor is full"
    )
    return f"~{_number(cycles)} cycle{'' if _number(cycles) == '1' else 's'} a turn{', all branches taken in' if has_branches else ''}: {why}"


def _number(cycles: float) -> str:
    return f"{cycles:.1f}".removesuffix(".0") if cycles < 10 else f"{cycles:.0f}"
