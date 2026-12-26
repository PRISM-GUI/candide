"""The memory of the program one debugs: where a value is, the bytes there, and to stop when it changes. gdb has a command of its own for
that, lldb the protocol's data breakpoints. On the session's thread: each question waits for its answer."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from candide.core.debugger import Memory
from candide.dap.connection import AdapterEnded
from candide.dap.only_reads import only_reads

if TYPE_CHECKING:
    from candide.dap.session import DebugSession

_PATIENCE = 30.0
_ADDRESS = re.compile(r"0x[0-9a-fA-F]+")
_NUMBER = re.compile(r"0[xX][0-9a-fA-F]+|[0-9]+")
_HARDWARE = re.compile(r"Hardware watchpoint (\d+)")
_SOFTWARE = re.compile(r"Watchpoint (\d+)")
_WORD, _MOST_WORDS = 8, 4  # a processor watches four of them; asked for more, gdb accepts and then cannot run the program
_LEAST_SHOWN, MOST_SHOWN = 256, 64 * 1024
_ONLY_A_VALUE = "write a name, a number, or what leads to a value, as `item->next`: no call, and nothing that changes the program"


class NoMemory(ValueError):
    """Why not; the message is for the user."""


@dataclass
class _Watched:
    expression: str
    again: str  # what gives the value in any function
    value: str
    number: str  # what the debugger calls it
    words: int  # of the processor's, that it takes


@dataclass(frozen=True)
class _Place:
    address: int
    type: str  # of a pointer to it
    size: int

    @property
    def words(self) -> int:
        return (self.address + self.size - 1) // _WORD - self.address // _WORD + 1


class ProgramMemory:
    def __init__(self, session: DebugSession, helper: str, can: Callable[[str], object], registers_at: Callable[[int, int], str]):
        """`can`: what the adapter says it can do, by the protocol's name. `registers_at`: what of a chip has registers among these bytes, "" for none."""
        self._session, self._helper, self._can, self._registers_at = session, helper, can, registers_at
        self._watched: list[_Watched] = []

    @property
    def watched(self) -> tuple[str, ...]:
        return tuple(each.expression for each in self._watched)

    def forget(self) -> None:
        """The program starts over: its values are elsewhere."""
        self._watched.clear()

    # Reading

    def read(self, expression: str, count: int, frame: int) -> Memory:
        """What a pointer leads to, else where the value itself is; from an address too, as 0x20000000. `count`: 0 for enough of it."""
        if _NUMBER.fullmatch(expression):
            return self._bytes(int(expression, 0), 0, "", count)
        _check(expression)
        answer = self._asked(expression, frame)
        if answer.get("type", "").rstrip().endswith("*") and (leads := self._pointed(answer)):
            return self._bytes(leads, 0, f"where {expression} leads", count)
        place = self._place(expression, frame)
        return self._bytes(place.address, place.size, _of_pointer(place.type), count)

    def _bytes(self, address: int, size: int, about: str, count: int) -> Memory:
        wanted = min(count or max(_LEAST_SHOWN, size), MOST_SHOWN)
        self._refuse_registers(address, wanted)
        try:
            data = self._session.read_memory(address, wanted).result(_PATIENCE)
        except AdapterEnded:
            raise
        except Exception:  # gdb reads all of it or nothing: a part may be there
            data = self._what_is_there(address, wanted)
        if not data:
            raise NoMemory(f"the program has no memory at {address:#x}")
        return Memory(address, size, about, data)

    def _refuse_registers(self, address: int, size: int) -> None:
        if there := self._registers_at(address, size):
            raise NoMemory(f"{there} has registers at {address:#x}, and to read one may act on it: open Peripherals among the variables")

    def _what_is_there(self, address: int, wanted: int) -> bytes:
        """Up to the end of the page."""
        page = 4096
        first = min(wanted, page - address % page)
        try:
            return self._session.read_memory(address, first).result(_PATIENCE)
        except AdapterEnded:
            raise
        except Exception:
            return b""

    def _asked(self, expression: str, frame: int) -> dict:
        """The expression only reads. With "hover", gdb sees to it too; lldb would read a smaller language, without `sizeof`."""
        context = "hover" if self._helper == "gdb" else "watch"
        return self._session.ask("evaluate", {"expression": expression, "frameId": frame, "context": context}).result(_PATIENCE)

    def _value(self, expression: str, frame: int) -> tuple[str, str]:
        answer = self._asked(expression, frame)
        return answer.get("type", ""), answer.get("result", "")

    def _pointed(self, answer: dict) -> int:
        """gdb shows the text a `char *` leads to, and its address aside; what lldb has there is where the pointer itself is."""
        aside = answer.get("memoryReference", "") if self._helper == "gdb" else ""
        found = _ADDRESS.search(aside or answer.get("result", ""))
        return int(found[0], 16) if found else 0

    def _place(self, expression: str, frame: int) -> _Place:
        kind, said = self._value(f"&({expression})", frame)
        address = _ADDRESS.search(said)
        if address is None:
            raise NoMemory(f"{expression} has no place in memory: {said}")
        size = self._value(f"sizeof({expression})", frame)[1]
        return _Place(int(address[0], 16), kind, int(size) if size.isdecimal() else 0)

    # Stopping when a value changes

    def watch(self, expression: str, frame: int) -> None:
        if expression in self.watched:
            return
        _check(expression)
        place = self._place(expression, frame)
        if place.words > _MOST_WORDS or not place.size:
            raise NoMemory(f"{expression} has {place.size} bytes, more than the processor can watch: choose a part of it")
        if place.words + sum(each.words for each in self._watched) > _MOST_WORDS:
            raise NoMemory("the processor watches no more values at once: stop watching another first")
        self._refuse_registers(place.address, place.size)
        number = self._watch_by_command(expression, frame) if self._helper == "gdb" else self._watch_by_protocol(place)
        again = f"*(({place.type}){place.address:#x})"
        self._watched.append(_Watched(expression, again, self._value_now(again, frame), number, place.words))

    def unwatch(self, expression: str, frame: int) -> None:
        found = next((each for each in self._watched if each.expression == expression), None)
        if found is None:
            return
        self._watched.remove(found)
        if self._helper == "gdb":
            self._session.evaluate(f"delete {found.number}", frame, "repl").result(_PATIENCE)
        else:
            self._send()

    def _watch_by_command(self, expression: str, frame: int) -> str:
        said = self._session.evaluate(f"watch -l {expression}", frame, "repl").result(_PATIENCE).value
        if found := _HARDWARE.search(said):
            return found[1]
        if found := _SOFTWARE.search(said):  # gdb would run the program one instruction at a time
            self._session.evaluate(f"delete {found[1]}", frame, "repl").result(_PATIENCE)
            raise NoMemory("the processor has no place left to watch it")
        raise NoMemory(said.strip() or "gdb does not watch it")

    def _watch_by_protocol(self, place: _Place) -> str:
        if not self._can("supportsDataBreakpoints"):
            raise NoMemory("this debugger does not stop when a value changes")
        asked = {"name": f"{place.address:#x}", "asAddress": True, "bytes": place.size}
        said = self._session.ask("dataBreakpointInfo", asked).result(_PATIENCE)
        if not said.get("dataId"):
            raise NoMemory(said.get("description") or "the debugger does not watch it")
        trouble = self._send(said["dataId"])
        if trouble:
            self._send()
            raise NoMemory(trouble)
        return said["dataId"]

    def _send(self, *more: str) -> str:
        """All of them each time; why the last is refused."""
        wanted = [{"dataId": number, "accessType": "write"} for number in (*(each.number for each in self._watched), *more)]
        answers = self._session.ask("setDataBreakpoints", {"breakpoints": wanted}).result(_PATIENCE).get("breakpoints") or [{}]
        return "" if not wanted or answers[-1].get("verified") else answers[-1].get("message") or "the processor has no place left to watch it"

    def _value_now(self, again: str, frame: int) -> str:
        try:
            return self._value(again, frame)[1]
        except AdapterEnded:
            raise
        except Exception:  # a language that says it otherwise, a type without a name
            return ""

    def changed(self, frame: int) -> str:
        """Which of them changed since the last stop: "total: 2 → 5"."""
        said = []
        for each in self._watched:
            before, each.value = each.value, self._value_now(each.again, frame)
            if before != each.value:
                said.append(f"{each.expression}: {before} \u2192 {each.value}")
        return ", ".join(said)


def _check(expression: str) -> None:
    if not only_reads(expression):
        raise NoMemory(_ONLY_A_VALUE)


def _of_pointer(kind: str) -> str:
    """The type of what `kind` points to: "char (*)[8]" is a char [8]."""
    kind = kind.strip()
    return kind[:-1].rstrip() if kind.endswith("*") else kind.replace("(*)", "", 1)
