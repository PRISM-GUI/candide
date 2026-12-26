"""The registers of the chip a program is debugged on, as one more scope of its frames. Nothing is read before its row is opened, and
then each register by itself, in its own size: a chip's registers are no memory, reading some more than asked would act on it."""

from __future__ import annotations

import pathlib
from concurrent.futures import Future

from candide.core.chip_registers import Chip, Peripheral, Register
from candide.core.debugger import EvalResult, Scope, Variable, when_all_done
from candide.dap.session import DebugSession, mapped

_FIRST = 2**40  # over any number an adapter gives, which has 31 bits


class WithRegisters:
    """What a session shows, and the peripherals of the chip. `chip`: or why they are not known."""

    def __init__(self, session: DebugSession, chip: Chip | str):
        self._session = session
        self._scope = Scope(f"Peripherals: {chip}", 0) if isinstance(chip, str) else Scope("Peripherals", _FIRST)
        self._opened: list[Chip | Peripheral | tuple[Register, int]] = [] if isinstance(chip, str) else [chip]
        self._places: dict[object, int] = {}

    def scopes(self, frame_id: int) -> Future:
        return mapped(self._session.scopes(frame_id), lambda scopes: [*scopes, self._scope])

    def evaluate(self, expression: str, frame_id: int, context: str) -> Future[EvalResult]:
        return self._session.evaluate(expression, frame_id, context)

    def write_value(self, expression: str, frame_id: int, path: pathlib.Path) -> str:
        return self._session.write_value(expression, frame_id, path)

    @property
    def has_memory(self) -> bool:
        return self._session.has_memory

    @property
    def watched(self) -> tuple[str, ...]:
        return self._session.watched

    def memory(self, expression: str, count: int, frame_id: int) -> Future:
        return self._session.memory(expression, count, frame_id)

    def stop_on_change(self, expression: str, on: bool, frame_id: int) -> Future:
        return self._session.stop_on_change(expression, on, frame_id)

    def frames(self, thread: int) -> Future:
        return self._session.frames(thread)

    def variables(self, ref: int) -> Future:
        if ref < _FIRST:
            return self._session.variables(ref)
        match self._opened[ref - _FIRST]:
            case Chip(peripherals):
                return _now([Variable(each.name, each.text, "", self._ref(each.name, each)) for each in peripherals])
            case Peripheral() as peripheral:
                return self._read(peripheral.registers())
            case (register, value):
                return _now([Variable(field.name, field.said(value), "", 0) for field in register.fields])

    def _read(self, registers: tuple[Register, ...]) -> Future:
        reads = [None if register.unread else self._session.read_memory(register.address, register.size) for register in registers]
        rows: Future = Future()
        when_all_done([read for read in reads if read is not None], lambda: rows.set_result([self._row(*each) for each in zip(registers, reads)]))
        return rows

    def _row(self, register: Register, read: Future | None) -> Variable:
        if read is None:
            return Variable(register.name, register.unread, "", 0)
        if error := read.exception():
            return Variable(register.name, f"cannot be read: {error}", "", 0)
        if len(read.result()) != register.size:
            return Variable(register.name, "cannot be read", "", 0)
        # simplify: a chip whose words begin with their highest byte is read wrong; none of those Candide knows. Upgrade: <cpu><endian>.
        value = int.from_bytes(read.result(), "little")
        return Variable(register.name, register.said(value), "", self._ref((register.name, register.address), (register, value)) if register.fields else 0)

    def _ref(self, key: object, opened: Peripheral | tuple[Register, int]) -> int:
        """Always the same for a row, which has what was read last."""
        place = self._places.setdefault(key, len(self._opened))
        if place == len(self._opened):
            self._opened.append(opened)
        else:
            self._opened[place] = opened
        return _FIRST + place


def _now(rows: list[Variable]) -> Future:
    done: Future = Future()
    done.set_result(rows)
    return done
