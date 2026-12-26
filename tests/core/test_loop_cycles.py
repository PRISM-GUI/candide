"""The loops of some assembly, and what llvm-mca's answer about them says."""

import json

import pytest

from candide.core import loop_cycles
from candide.core.assembly import Function, Row, listing


def _function(*texts):
    return Function("f", rows=[Row(text.removesuffix(":"), None, is_label=text.endswith(":")) for text in texts])


SUM = _function("xorl\t%eax, %eax", ".L2:", "vaddss\t(%rdi,%rax,4), %xmm0, %xmm0", "addq\t$1, %rax", "cmpq\t%rax, %rsi", "jne\t.L2", "ret")


def _spans(*functions):
    return [(loop.function, loop.first, loop.last) for loop in loop_cycles.loops(functions)]


def test_a_loop_goes_from_a_label_to_the_jump_back_to_it():
    assert _spans(_function("ret"), SUM) == [(1, 1, 5)]


def test_of_loops_in_loops_only_the_inner_ones():
    nested = _function(".L1:", "nop", ".L2:", "addq\t$1, %rax", "jne\t.L2", "decq\t%rcx", "jne\t.L1", ".L3:", "decq\t%rcx", "jne\t.L3")
    assert _spans(nested) == [(0, 2, 4), (0, 7, 9)]


def test_a_loop_with_two_jumps_back_ends_at_the_last():
    assert _spans(_function(".L1:", "decq\t%rcx", "je\t.L1", "decq\t%rdx", "jne\t.L1")) == [(0, 0, 4)]


@pytest.mark.parametrize("call", ["call\tprintf", "bl\tprintf", "blr\tx8", "jal\tra,printf", "ret", "retq", "bx\tlr", "pop\t{r4, pc}"])
def test_a_loop_that_calls_or_leaves_is_not_estimated(call):
    assert _spans(_function(".L1:", call, "bne\t.L1")) == []


@pytest.mark.parametrize("jump", ["b.ne\t.L1", "cbnz\tw0, .L1", "bnez\ta5,.L1", "bgt\t.L1", "tbz\tw0, #3, .L1", "j\t.L1"])
def test_the_jumps_of_other_processors(jump):
    assert _spans(_function(".L1:", "nop", jump)) == [(0, 0, 2)]


def test_a_jump_forward_is_no_loop():
    assert _spans(_function("je\t.L1", "nop", ".L1:", "ret")) == []


def test_the_loops_are_written_as_regions():
    text = loop_cycles.written(loop_cycles.loops([SUM]), is_arm=False)
    assert text.startswith("# LLVM-MCA-BEGIN 0\n.L2:\n\tvaddss\t") and text.endswith("\tjne\t.L2\n# LLVM-MCA-END 0\n")
    assert loop_cycles.written([], is_arm=True).split() == [".syntax", "unified", ".thumb"]


def _answer(cycles, alone, latencies=(9, 1, 1, 1)):
    region = {
        "Name": "0", "InstructionInfoView": {"InstructionList": [{"Latency": each} for each in latencies]},
        "SummaryView": {"TotalCycles": cycles, "Iterations": 200, "BlockRThroughput": alone},
    }
    return json.dumps({"CodeRegions": [region], "TargetInfo": {"CPUName": "znver3"}})


def test_a_loop_that_waits_for_itself_says_so():
    said, processor = loop_cycles.notes(_answer(808, 1), loop_cycles.loops([SUM]))
    assert processor == "znver3"
    assert said == {(0, 1): "~4 cycles a turn: waits for the turn before (else 1)", (0, 2): "9 cycles"}


def test_a_loop_that_fills_the_processor_says_so():
    said, _processor = loop_cycles.notes(_answer(281, 1.3333), loop_cycles.loops([SUM]))
    assert said[0, 1] == "~1.4 cycles a turn: the processor is full"


def test_branches_inside_are_said():
    branchy = _function(".L2:", "je\t.L4", "nop", ".L4:", "jne\t.L2")
    said, _processor = loop_cycles.notes(_answer(200, 1, (1, 1, 1)), loop_cycles.loops([branchy]))
    assert said[0, 0].startswith("~1 cycle a turn, all branches taken in: ")


def test_an_answer_of_other_instructions_says_nothing():
    assert loop_cycles.notes(_answer(808, 1, (9, 1)), loop_cycles.loops([SUM]))[0] == {}


@pytest.mark.parametrize("answer", ["", "{}", '{"CodeRegions": 3}', '{"CodeRegions": [{"Name": "7"}]}'])
def test_an_answer_not_understood(answer):
    with pytest.raises(ValueError):
        loop_cycles.notes(answer, loop_cycles.loops([SUM]))


def test_the_notes_stand_on_their_lines():
    shown = listing([_function("ret"), SUM], {}, 100, {(1, 1): "a turn", (1, 2): "9 cycles"})
    assert [shown.text.split("\n")[row].split()[0] + " " + text for row, text in shown.notes] == [".L2: a turn", "vaddss 9 cycles"]
    assert listing([SUM], {}, 3, {(0, 1): "a turn", (0, 2): "9 cycles"}).notes == ((2, "a turn"),)
