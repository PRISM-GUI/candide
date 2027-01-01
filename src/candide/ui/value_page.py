"""A value of the program one debugs, as a table with its plot, in a tab: read again at each stop."""

from __future__ import annotations

import pathlib
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from candide.core.data_file import DataFile
from candide.ui.data_page import IMAGE, NO_PLOT, DataPage

PREFIX = "value:"  # and the expression: the tab's key among the files
MEMORY = "memory:"  # and the expression: its bytes
MANUAL = "manual:"  # and the name of a function
IN_KERNEL = "variable:"  # and the script or the notebook, and the variable's name
INTERFACE = "interface:"  # and the release it is compared with
INSTRUCTIONS = "instructions:"  # the instructions of the program one debugs, round where it is
_QUICK = 0.5  # seconds: what takes longer to read is read again when its tab is chosen
_LEAST_OF_MATRIX = 9  # columns: fewer are curves, as the x, y and z of points
_FILE = "read.value"


def is_value_key(key: str) -> bool:
    return key.startswith((PREFIX, MEMORY, MANUAL, IN_KERNEL, INSTRUCTIONS, INTERFACE))


def variable_key(path: str, name: str) -> str:
    return f"{IN_KERNEL}{path}:{name}"


def value_of(key: str) -> str:
    if key.startswith(IN_KERNEL):
        return key.rpartition(":")[2]
    if key.startswith(MANUAL):
        return f"man {key.removeprefix(MANUAL)}"
    if key.startswith(MEMORY):
        return f"Memory: {key.removeprefix(MEMORY)}"
    if key.startswith(INTERFACE):
        return f"Interface since {key.removeprefix(INTERFACE)}"
    if key.startswith(INSTRUCTIONS):
        return "Instructions"
    return key.removeprefix(PREFIX)


def _is_matrix(names: list[str]) -> bool:
    return len(names) >= _LEAST_OF_MATRIX and all(name.startswith("column ") for name in names)


class ValuePage(DataPage):
    def __init__(self, window, expression: str, number: str, worker: ThreadPoolExecutor):
        self._is_old, self._cut, self._took, self._read_once = False, "", 0.0, False
        super().__init__(window, expression, number, worker)

    def head(self, vb) -> None:
        vb.hstack(lambda: (vb.widget(self.note), vb.spacer()))

    def read(self) -> None:
        self._is_old = False
        self.later(self._fetched, self._opened)

    def stopped(self, is_shown: bool) -> None:
        self._is_old = True
        if is_shown or self._took < _QUICK:
            self.read()

    def chosen(self) -> None:
        if self._is_old:
            self.read()

    def _fetched(self) -> DataFile:
        """On the worker."""
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="candide-value-") as folder:
            path = pathlib.Path(folder) / _FILE
            cut = self._write(path)
            file = DataFile(path)
        self._cut, self._took = cut, time.monotonic() - started
        return file

    def _write(self, path: pathlib.Path) -> str:
        return self.w.core.debugger.write_value(self.path, path)

    def _opened(self, done) -> None:
        super()._opened(done)
        if done.exception() is None and not self._read_once:
            self._read_once = True
            numbers = [name for name in self.first.options if name not in (NO_PLOT, IMAGE)]
            if numbers:
                self.first.value = IMAGE if _is_matrix(numbers) else numbers[0]

    def _said(self, file: DataFile) -> str:
        return ", ".join(filter(None, [self._cut, super()._said(file)]))


class VariablePage(ValuePage):
    """Of the kernel of a script or a notebook: read again when a cell has run."""

    def __init__(self, window, script: str, name: str, number: int, worker: ThreadPoolExecutor):
        self.script = script
        super().__init__(window, name, number, worker)

    def _write(self, path: pathlib.Path) -> str:
        return self.w._memory.write(self.script, self.path, path)
