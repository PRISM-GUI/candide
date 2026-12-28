"""The packages that are compiled while an environment is made, which takes minutes, though PyPI has them ready for an older Python: said while
it lasts, as nothing else tells it."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from candide.core.ansi import strip_ansi

_BUILDING = re.compile(r"\s*Building ([A-Za-z0-9][\w.-]*)==([\w.!+-]+)\s*")  # uv's; with a place behind it, the project's own
_MOST = 8  # packages PyPI is asked about


class Compiled(NamedTuple):
    packages: tuple[str, ...]  # and their versions
    python: str  # the newest that has them all ready


class CompiledWatch:
    """For one installation. `ready_for(name, version)`: the newest Python it is ready for, "" when that is not known; asked apart, as it asks PyPI."""

    def __init__(self, python: str, ready_for: Callable[[str, str], str], changed: Callable[[Compiled], None]):
        self._minor = _minor(python)
        self._ready_for = ready_for
        self._changed = changed
        self._asked: set[tuple[str, str]] = set()
        self._older: dict[str, str] = {}
        self._telling, self._closed = threading.Lock(), False
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-pypi")

    def read(self, line: str) -> list[str]:
        """Each line that the installer prints, shown as it is."""
        found = _BUILDING.fullmatch(strip_ansi(line))
        if found and found.groups() not in self._asked and len(self._asked) < _MOST:
            self._asked.add(found.groups())
            self._worker.submit(self._ask, *found.groups())
        return [line]

    def _ask(self, name: str, version: str) -> None:
        python = self._ready_for(name, version)
        with self._telling:
            if python and _minor(python) < self._minor and not self._closed:
                self._older[f"{name} {version}"] = python
                self._changed(Compiled(tuple(self._older), min(self._older.values(), key=_minor)))

    def close(self) -> None:
        """An answer that comes later is not told: another installation may run by then."""
        with self._telling:
            self._closed = True
        self._worker.shutdown(wait=False, cancel_futures=True)


def _minor(python: str) -> int:
    found = re.match(r"3\.(\d+)", python)
    return int(found[1]) if found else 0
