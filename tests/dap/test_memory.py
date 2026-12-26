"""Where a value is, its bytes, and to stop when it changes, with what gdb and lldb-dap were seen to answer (tests/plugins/test_debug_native.py
runs the real ones)."""

from concurrent.futures import Future

import pytest

from candide.core.debugger import EvalResult
from candide.dap.connection import DapError
from candide.dap.memory import NoMemory, ProgramMemory

FRAME = 5


class Session:
    def __init__(self, answers, memory=b""):
        self.answers, self.memory, self.asked = answers, memory, []

    def _done(self, answer):
        done = Future()
        done.set_exception(answer) if isinstance(answer, Exception) else done.set_result(answer)
        return done

    def ask(self, command, arguments):
        self.asked.append((command, arguments))
        key = arguments["expression"] if command == "evaluate" else command
        return self._done(self.answers.get(key, DapError(f'No symbol "{key}" in current context.')))

    def evaluate(self, expression, _frame, context):
        self.asked.append((context, expression))
        answer = self.answers[expression]
        return self._done(EvalResult(answer, "", 0))

    def read_memory(self, _address, count):
        return self._done(self.memory[:count] if self.memory else DapError("cannot be read"))


def _no_registers(_address, _size):
    return ""


def _value(result, kind="", **more):
    return {"result": result, "type": kind, **more}


INT = {"n": _value("3", "int"), "&(n)": _value("0x1000", "int *"), "sizeof(n)": _value("4", "unsigned long"), "*((int *)0x1000)": _value("3", "int")}
GDB = {**INT, "watch -l n": "Hardware watchpoint 2: -location n\n", "delete 2": ""}


def test_a_value_is_shown_where_it_is_and_a_pointer_where_it_leads():
    text = {"s": _value('"hello"', "char *", memoryReference="0x4010")}
    memory = ProgramMemory(Session({**INT, **text}, b"hello" + bytes(400)), "gdb", dict().get, _no_registers)
    found = memory.read("n", 0, FRAME)
    assert (found.address, found.size, found.about, len(found.data)) == (0x1000, 4, "int", 256)
    found = memory.read("s", 16, FRAME)
    assert (found.address, found.size, found.about, len(found.data)) == (0x4010, 0, "where s leads", 16)
    of_lldb = {"s": _value('0x0000000000004010 "hello"', "char *", memoryReference="0x7FFD2289E620")}  # there, of the pointer itself
    assert ProgramMemory(Session(of_lldb, b"hello"), "lldb", dict().get, _no_registers).read("s", 0, FRAME).address == 0x4010
    assert memory.read("0x20000000", 0, FRAME).address == 0x20000000


def test_what_cannot_be_read_is_said_and_nothing_is_called():
    session = Session(INT)
    memory = ProgramMemory(session, "gdb", dict().get, _no_registers)
    with pytest.raises(NoMemory, match="no memory at 0x1000"):
        memory.read("n", 0, FRAME)
    before = len(session.asked)
    for wrong in ("free(n)", "n = 4", "$_shell(\"ls\")", "n\nshell ls"):
        with pytest.raises(NoMemory, match="no call"):
            memory.read(wrong, 0, FRAME)
        with pytest.raises(NoMemory, match="no call"):
            memory.watch(wrong, FRAME)
    assert len(session.asked) == before


def test_gdb_stops_for_a_value_and_what_it_was_is_told():
    session = Session(dict(GDB))
    memory = ProgramMemory(session, "gdb", dict().get, _no_registers)
    memory.watch("n", FRAME)
    assert memory.watched == ("n",) and memory.changed(FRAME) == ""
    session.answers["*((int *)0x1000)"] = _value("4", "int")
    assert memory.changed(FRAME) == "n: 3 \u2192 4" and memory.changed(FRAME) == ""
    memory.unwatch("n", FRAME)
    assert memory.watched == () and session.asked[-1] == ("repl", "delete 2")


def test_lldb_is_asked_by_the_protocol():
    session = Session({**INT, "dataBreakpointInfo": {"dataId": "1000/4"}, "setDataBreakpoints": {"breakpoints": [{"verified": True}]}})
    memory = ProgramMemory(session, "lldb", {"supportsDataBreakpoints": True}.get, _no_registers)
    memory.watch("n", FRAME)
    assert ("dataBreakpointInfo", {"name": "0x1000", "asAddress": True, "bytes": 4}) in session.asked
    memory.unwatch("n", FRAME)
    assert session.asked[-1] == ("setDataBreakpoints", {"breakpoints": []})


def test_no_more_is_watched_than_the_processor_can():
    """gdb accepts them all, and then the program cannot go on."""
    large = {f"v{n}": (0x2000 + 32 * n, 16) for n in range(3)} | {"huge": (0x3000, 400)}
    answers = {}
    for name, (address, size) in large.items():
        answers |= {f"&({name})": _value(hex(address), "struct s *"), f"sizeof({name})": _value(str(size)), f"watch -l {name}": f"Hardware watchpoint {address}: x"}
    memory = ProgramMemory(Session(answers), "gdb", dict().get, _no_registers)
    memory.watch("v0", FRAME), memory.watch("v1", FRAME)
    with pytest.raises(NoMemory, match="no more values at once"):
        memory.watch("v2", FRAME)
    with pytest.raises(NoMemory, match="400 bytes"):
        memory.watch("huge", FRAME)
    assert memory.watched == ("v0", "v1")


def test_a_value_that_gdb_would_follow_step_by_step_is_not_watched():
    session = Session({**GDB, "watch -l n": "Watchpoint 2: -location n\n"})
    memory = ProgramMemory(session, "gdb", dict().get, _no_registers)
    with pytest.raises(NoMemory, match="no place left"):
        memory.watch("n", FRAME)
    assert memory.watched == () and session.asked[-1] == ("repl", "delete 2")


def test_the_registers_of_a_chip_are_neither_read_nor_watched_here():
    """To read one may act on it: a byte received is gone once read."""
    session = Session({**INT, "uart": _value("0x40011000", "USART_TypeDef *", memoryReference="0x40011000"), "watch -l n": "Hardware watchpoint 2: x"}, bytes(400))
    memory = ProgramMemory(session, "gdb", dict().get, lambda address, size: "USART1" if address < 0x40011400 and address + size > 0x1080 else "")
    for expression in ("uart", "0x40011000", "n"):  # the last is just before them
        with pytest.raises(NoMemory, match="USART1 has registers"):
            memory.read(expression, 0, FRAME)
    assert memory.read("n", 16, FRAME).data == bytes(16)
    memory.watch("n", FRAME)
    session.answers["&(uart->DR)"], session.answers["sizeof(uart->DR)"] = _value("0x40011004", "unsigned *"), _value("4")
    with pytest.raises(NoMemory, match="USART1 has registers"):
        memory.watch("uart->DR", FRAME)
