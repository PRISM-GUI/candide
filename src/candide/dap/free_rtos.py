"""The tasks of a program with FreeRTOS, as its kernel lists them: which one runs, which wait, and how much of its stack each never used.
Read from the kernel's own variables, by their names in its tasks.c."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from typing import TYPE_CHECKING

from candide.core.debugger import Variable
from candide.dap.connection import AdapterEnded

if TYPE_CHECKING:
    from candide.dap.session import DebugSession

_PATIENCE = 20.0
_READY = "pxReadyTasksLists"
_MOST_TASKS, _MOST_STACK = 200, 1 << 16
_PAINT = 0xA5  # what the kernel fills a new stack with, when it is to say how much was used
_TEXT = re.compile(r'"((?:[^"\\]|\\.)*)"')
_AFTER_TEXT = re.compile(r"(?:\\000)+$")
_NUMBER = re.compile(r"-?\d+")


class FreeRtosTasks:
    def __init__(self, session: DebugSession):
        self._session = session
        self._is_there: bool | None = None

    def is_there(self, frame: int) -> bool:
        """Its kernel is in the program: that does not change."""
        if self._is_there is None:
            try:
                self._is_there = self._number(f"sizeof({_READY})", frame) > 0
            except AdapterEnded:
                raise
            except Exception:  # no such name
                self._is_there = False
        return self._is_there

    def rows(self, frame: int) -> list[Variable]:
        # simplify: one processor; a chip with two (ESP32) has the task of its first as the one that runs. Upgrade: read all of pxCurrentTCBs.
        running = self._running(frame)
        found = {address: (state, self._task(address, state, frame)) for state, address in self._listed(running, frame)}
        if not found:
            return [Variable("No task yet", "", "", 0)]
        return [task for _state, task in sorted(found.values(), key=lambda each: each[0] != "running")]

    def _running(self, frame: int) -> int:
        try:
            return self._number("(unsigned long)pxCurrentTCB", frame)
        except AdapterEnded:
            raise
        except Exception:  # its name since version 11 for several processors, and in ESP-IDF
            return self._number("(unsigned long)pxCurrentTCBs[0]", frame)

    def _listed(self, running: int, frame: int) -> Iterator[tuple[str, int]]:
        """What each task does and its address: those that could run by priority, the highest first."""
        priorities = self._number(f"sizeof({_READY}) / sizeof({_READY}[0])", frame)
        lists = [
            *(("ready", f"{_READY}[{priority}]") for priority in reversed(range(priorities))), ("ready", "xPendingReadyList"),
            ("waits", "(*pxDelayedTaskList)"), ("waits", "(*pxOverflowDelayedTaskList)"), ("", "xSuspendedTaskList"),
        ]
        members = ((state, address) for state, name in lists for address in self._members(name, frame))
        for state, address in itertools.islice(members, _MOST_TASKS):
            yield "running" if address == running else state or self._without_end(address, frame), address

    def _members(self, name: str, frame: int) -> Iterator[int]:
        """Of one of the kernel's lists, the tasks. It is a circle."""
        try:
            count, item = self._number(f"{name}.uxNumberOfItems", frame), self._number(f"(unsigned long){name}.xListEnd.pxNext", frame)
        except AdapterEnded:
            raise
        except Exception:  # this kernel is made without it, or has not started
            return
        for _ in range(min(count, _MOST_TASKS)):
            yield self._number(f"(unsigned long)((ListItem_t *){item:#x})->pvOwner", frame)
            item = self._number(f"(unsigned long)((ListItem_t *){item:#x})->pxNext", frame)

    def _without_end(self, address: int, frame: int) -> str:
        """The kernel keeps those suspended with those that wait however long it takes."""
        waits = self._number(f"(unsigned long)((TCB_t *){address:#x})->xEventListItem.pvContainer", frame)
        return "waits" if waits else "suspended, or waits for a notification"

    def _task(self, address: int, state: str, frame: int) -> Variable:
        task = f"((TCB_t *){address:#x})"
        name = _TEXT.search(self._answer(f"{task}->pcTaskName", frame).get("result", ""))
        priority = self._number(f"{task}->uxPriority", frame)
        whole = f"*(TCB_t *){address:#x}"
        said = ", ".join(filter(None, [state, f"priority {priority}", self._stack(task, frame)]))
        return Variable(_AFTER_TEXT.sub("", name[1]).replace('\\"', '"') if name else f"{address:#x}", said, "", self._answer(whole, frame).get("variablesReference", 0), whole)

    def _stack(self, task: str, frame: int) -> str:
        # simplify: a stack that grows down, as on every chip Candide loads. Upgrade: portSTACK_GROWTH.
        last, top = (self._number(f"(unsigned long){task}->{name}", frame) for name in ("pxStack", "pxTopOfStack"))
        if not 0 < top - last <= _MOST_STACK:
            return "its stack is full or was written over" if top <= last else ""
        there = self._session.read_memory(last, top - last).result(_PATIENCE)
        unused = next((at for at, byte in enumerate(there) if byte != _PAINT), len(there))
        return f"{unused} bytes of its stack never used" if unused else f"{top - last} bytes of its stack free when it last stopped"

    def _number(self, expression: str, frame: int) -> int:
        said = _NUMBER.match(self._answer(expression, frame).get("result", ""))
        if said is None:
            raise ValueError(f"{expression} is no number")
        return int(said[0])

    def _answer(self, expression: str, frame: int) -> dict:
        """Ours, which only read; "hover" has gdb see to it as well."""
        return self._session.ask("evaluate", {"expression": expression, "frameId": frame, "context": "hover"}).result(_PATIENCE)
