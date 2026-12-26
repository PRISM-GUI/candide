"""The tasks of FreeRTOS, from the kernel's variables as gdb showed them for its version 11 on an emulated Cortex-M4."""

import re
from concurrent.futures import Future

import pytest

from candide.dap.connection import DapError
from candide.dap.free_rtos import FreeRtosTasks

FRAME = 3
READY = "pxReadyTasksLists"


class Task:
    def __init__(self, address, name, priority, stack, event=0):
        self.address, self.name, self.priority, self.stack, self.event = address, name, priority, stack, event


class Program:
    """A kernel with these lists. `stack` of a task: (its end, where it is now), and what it holds between."""

    def __init__(self, lists, running, current="pxCurrentTCB"):
        self.lists, self.asked = lists, []
        self.tasks = {task.address: task for tasks in lists.values() for task in tasks}
        self.known = {f"sizeof({READY})": 100, f"sizeof({READY}) / sizeof({READY}[0])": 5, f"(unsigned long){current}": running}
        for name, tasks in lists.items():
            items = [task.address + 4 for task in tasks]
            self.known |= {f"{name}.uxNumberOfItems": len(tasks), f"(unsigned long){name}.xListEnd.pxNext": items[0] if items else 1}
            for item, after in zip(items, [*items[1:], 1]):
                self.known |= {f"(unsigned long)((ListItem_t *){item:#x})->pvOwner": item - 4, f"(unsigned long)((ListItem_t *){item:#x})->pxNext": after}

    def _of_task(self, expression):
        if (found := re.fullmatch(r"(?:\(unsigned long\))?\(\(TCB_t \*\)(0x\w+)\)->([\w.]+)", expression)) is None:
            return None
        task = self.tasks[int(found[1], 16)]
        padded = '"' + task.name.replace('"', '\\"') + "\\000" * (15 - len(task.name)) + '"'
        return {"pcTaskName": padded, "uxPriority": task.priority, "pxStack": task.stack[0], "pxTopOfStack": task.stack[1], "xEventListItem.pvContainer": task.event}[found[2]]

    def ask(self, command, arguments):
        expression, done = arguments["expression"], Future()
        self.asked.append((command, arguments["context"], arguments["frameId"], expression))
        said = self.known.get(expression, self._of_task(expression))
        if expression.startswith("*(TCB_t *)"):
            done.set_result({"result": "", "variablesReference": 77})
        elif said is None:
            done.set_exception(DapError(f'No symbol "{expression}" in current context.'))
        else:
            done.set_result({"result": str(said), "variablesReference": 0})
        return done

    def read_memory(self, address, count):
        done = Future()
        done.set_result(next(task.stack[2] for task in self.tasks.values() if task.stack[0] == address)[:count])
        return done


def _lists(**more):
    return {**{f"{READY}[{n}]": [] for n in range(5)}, "xPendingReadyList": [], "(*pxDelayedTaskList)": [], "(*pxOverflowDelayedTaskList)": [], **more}


PAINTED = b"\xa5" * 400 + b"\x01" * 36


def test_each_task_says_what_it_does_and_the_stack_it_never_used():
    program = Program(_lists(**{
        f"{READY}[0]": [Task(0x100, "IDLE", 0, (0x1000, 0x11B4, PAINTED))], f"{READY}[1]": [Task(0x200, 'work "a"', 1, (0x2000, 0x21B4, PAINTED))],
        "(*pxDelayedTaskList)": [Task(0x300, "blink", 3, (0x3000, 0x31B4, bytes(500)))],
        "xSuspendedTaskList": [Task(0x400, "sleeper", 4, (0x4000, 0x41B4, PAINTED)), Task(0x500, "reader", 2, (0x5000, 0x5000, b""), event=0x900)],
    }), running=0x200)
    tasks = FreeRtosTasks(program)
    assert tasks.is_there(FRAME)
    rows = tasks.rows(FRAME)
    assert [(row.name, row.value) for row in rows] == [
        ('work "a"', "running, priority 1, 400 bytes of its stack never used"), ("IDLE", "ready, priority 0, 400 bytes of its stack never used"),
        ("blink", "waits, priority 3, 436 bytes of its stack free when it last stopped"),  # its kernel does not fill the stacks
        ("sleeper", "suspended, or waits for a notification, priority 4, 400 bytes of its stack never used"),
        ("reader", "waits, priority 2, its stack is full or was written over"),
    ]
    assert rows[0].expression == "*(TCB_t *)0x200" and rows[0].ref == 77
    assert {(command, context, frame) for command, context, frame, _ in program.asked} == {("evaluate", "hover", FRAME)}


def test_the_kernel_of_an_esp32_has_one_more_letter():
    program = Program(_lists(**{f"{READY}[1]": [Task(0x200, "main", 1, (0x2000, 0x21B4, PAINTED))]}), running=0x200, current="pxCurrentTCBs[0]")
    assert [row.value.partition(",")[0] for row in FreeRtosTasks(program).rows(FRAME)] == ["running"]  # and no list of suspended ones


def test_before_the_kernel_starts_there_is_no_task():
    assert [row.name for row in FreeRtosTasks(Program(_lists(), running=0)).rows(FRAME)] == ["No task yet"]


def test_a_list_that_was_written_over_ends():
    program = Program(_lists(**{f"{READY}[1]": [Task(0x200, "a", 1, (0x2000, 0x21B4, PAINTED))]}), running=0x200)
    program.known |= {f"{READY}[1].uxNumberOfItems": 2**31, "(unsigned long)((ListItem_t *)0x204)->pxNext": 0x204}
    assert len(FreeRtosTasks(program).rows(FRAME)) == 1


@pytest.mark.parametrize("asked", [1, 3])
def test_a_program_without_the_kernel_is_asked_once(asked):
    program = Program({}, running=0)
    program.known = {}
    tasks = FreeRtosTasks(program)
    assert [tasks.is_there(FRAME) for _ in range(asked)] == [False] * asked and len(program.asked) == 1
