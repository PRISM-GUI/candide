"""The registers of the chip a program is debugged on, and the tasks of its FreeRTOS, as more scopes of its frames. Nothing is read before its row is opened, and
then each register by itself, in its own size: a chip's registers are no memory, reading some more than asked would act on it."""

from __future__ import annotations

import pathlib
from concurrent.futures import Future

from candide.core.chip_registers import Chip, Peripheral, Register
from candide.core.debugger import EvalResult, Scope, Variable, when_all_done
from candide.dap.free_rtos import FreeRtosTasks
from candide.dap.session import DebugSession

_TASKS = 2**39  # over any number an adapter gives, which has 31 bits
_FIRST = 2**40
_PATIENCE = 60.0


class WithBoard:
    """What a session shows, the tasks and the peripherals of the chip. `chip`: or why they are not known, None when no word is needed."""

    def __init__(self, session: DebugSession, chip: Chip | str | None):
        self._session, self._tasks, self._frame = session, FreeRtosTasks(session), 0
        self._scopes = [] if chip is None else [Scope(f"Peripherals: {chip}", 0) if isinstance(chip, str) else Scope("Peripherals", _FIRST)]
        self._opened: list[Chip | Peripheral | tuple[Register, int]] = [chip] if isinstance(chip, Chip) else []
        self._places: dict[object, int] = {}

    def scopes(self, frame_id: int) -> Future:
        self._frame = frame_id
        return self._session.answering(self._all_scopes, frame_id)

    def _all_scopes(self, frame_id: int) -> list[Scope]:
        scopes = self._session.scopes(frame_id).result(_PATIENCE)
        return [*scopes, *([Scope("Tasks of FreeRTOS", _TASKS)] if self._tasks.is_there(frame_id) else []), *self._scopes]

    def evaluate(self, expression: str, frame_id: int, context: str) -> Future[EvalResult]:
        return self._session.evaluate(expression, frame_id, context)

    def write_value(self, expression: str, frame_id: int, path: pathlib.Path) -> str:
        return self._session.write_value(expression, frame_id, path)

    @property
    def has_memory(self) -> bool:
        return self._session.has_memory

    @property
    def has_instructions(self) -> bool:
        return self._session.has_instructions

    @property
    def watched(self) -> tuple[str, ...]:
        return self._session.watched

    def memory(self, expression: str, count: int, frame_id: int) -> Future:
        return self._session.memory(expression, count, frame_id)

    def stop_on_change(self, expression: str, on: bool, frame_id: int) -> Future:
        return self._session.stop_on_change(expression, on, frame_id)

    def set_value(self, expression: str, value: str, frame_id: int, holder: int = 0, name: str = "") -> Future:
        """A register or a task of the chip is no value of the program: only those can be changed."""
        if holder >= _TASKS:  # the numbers this side makes up, over any that an adapter gives
            return _failed(ValueError("only the program's own variables can be changed"))
        return self._session.set_value(expression, value, frame_id, holder, name)

    def frames(self, thread: int) -> Future:
        return self._session.frames(thread)

    def variables(self, ref: int) -> Future:
        if ref == _TASKS:
            return self._session.answering(self._tasks.rows, self._frame)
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


def _failed(error: Exception) -> Future:
    failed: Future = Future()
    failed.set_exception(error)
    return failed
