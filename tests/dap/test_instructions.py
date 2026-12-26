"""The instructions round a place, with what gdb 18 and lldb 22 answer. The real ones: tests/plugins/test_debug_native.py."""

from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from candide.core.debugger import Frame
from candide.dap.connection import AdapterEnded, DapError
from candide.dap.instructions import around

START, HERE = 0x401000, 0x401007
SIZES = (1, 3, 3, 2, 5, 1)  # of the function's instructions: the third is where the program is


class _Debugger:
    """gdb's own way for those above: the last ones of what it read below."""

    def __init__(self, symbol, fails=()):
        self.asked, self._symbol, self._fails = [], symbol, fails

    def evaluate(self, expression, _frame, context):
        assert (expression, context) == (f"info symbol {HERE:#x}", "repl")
        return _done(SimpleNamespace(value=self._symbol))

    def ask(self, _command, said):
        self.asked.append((int(said["memoryReference"], 16), said["instructionOffset"], said["instructionCount"]))
        start, offset, count = self.asked[-1]
        if error := next((each for at, each in self._fails if at == start), None):
            return _failed(error)
        every = [START + sum(SIZES[:at]) for at in range(len(SIZES))]
        every = [each for each in every if each >= start][: offset + count][offset:]
        return _done({"instructions": [{"address": hex(each), "instruction": "nop"} for each in every]})


def _done(value):
    done = Future()
    done.set_result(value)
    return done


def _failed(error):
    done = Future()
    done.set_exception(error)
    return done


def _around(debugger, before=1, after=1):
    found = around(debugger, "gdb", Frame(1, "f", "a.c", 1, 1, hex(HERE)), before, after, str)
    return [each.address - START for each in found], [each.here for each in found].index(True)


@pytest.mark.parametrize("before, after, found", [(1, 1, ([4, 7, 9], 1)), (9, 9, ([0, 1, 4, 7, 9, 14], 3)), (0, 0, ([7], 0))])
def test_those_above_are_read_from_the_start_of_the_function(before, after, found):
    assert _around(_Debugger("twice(int) + 7 in section .text of /p/prog\n"), before, after) == found


@pytest.mark.parametrize("said", ["twice in section .text\n", "No symbol matches 0x401007.\n", "f + 900000 in section .text\n"])
def test_at_a_start_without_a_function_or_too_far_only_those_below_are_shown(said):
    assert _around(_Debugger(said)) == ([7, 9], 0)


def test_what_goes_past_the_end_of_the_memory_leaves_those_below():
    assert _around(_Debugger("f + 7 in section .text\n", [(START, DapError("Cannot access memory"))])) == ([7, 9], 0)
    with pytest.raises(AdapterEnded):
        _around(_Debugger("f + 7 in section .text\n", [(START, AdapterEnded("gone"))]))
