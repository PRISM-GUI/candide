from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import ctypes
import io
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from IPython.core.completer import provisionalcompleter
from IPython.core.interactiveshell import InteractiveShell

from candide.core.core import Core

T = TypeVar("T")


@dataclass(frozen=True)
class CellResult:
    stdout: str
    stderr: str
    result: str | None
    error: str | None


class _Shell(InteractiveShell):
    def enable_gui(self, gui: str | None = None) -> None:
        pass


def _create_shell(core: Core) -> InteractiveShell:
    _Shell.clear_instance()
    shell = _Shell.instance(colors="neutral", autocall=0)
    shell.user_ns["core"] = core
    shell.user_ns["run"] = core.commands.run
    return shell


class Kernel:
    def __init__(self, core: Core):
        self._shell = _create_shell(core)
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._started = threading.Event()
        self._thread_id: int | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._started.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="candide-kernel"
        )
        self._thread.start()
        self._started.wait(10)

    def stop(self) -> None:
        loop, self._loop = self._loop, None
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(10)
            self._thread = None
        self._thread_id = None

    def execute(self, code: str, timeout: float | None = None) -> CellResult:
        return self._run_sync(lambda: self._execute(code), timeout)

    def complete(self, code: str, cursor: int) -> list[str]:
        try:
            return list(self._run_sync(lambda: self._complete(code, cursor), timeout=5))
        except concurrent.futures.TimeoutError:
            return []

    def interrupt(self) -> None:
        thread_id = self._thread_id
        if thread_id is None:
            return
        ctypes.pythonapi.PyThreadState_SetAsyncExc(
            ctypes.c_ulong(thread_id), ctypes.py_object(KeyboardInterrupt)
        )

    def _execute(self, code: str) -> CellResult:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            execution = self._shell.run_cell(code)
        error = execution.error_before_exec or execution.error_in_exec
        return CellResult(
            stdout=stdout.getvalue(),
            stderr=stderr.getvalue(),
            result=_result_text(execution.result),
            error=_error_text(error) if error is not None else None,
        )

    def _complete(self, code: str, cursor: int) -> list[str]:
        with provisionalcompleter():
            return [
                item.text for item in self._shell.Completer.completions(code, cursor)
            ]

    def _run_sync(self, function: Callable[[], T], timeout: float | None = None) -> T:
        loop = self._loop
        if loop is None:
            raise RuntimeError("Kernel is not running")
        future: concurrent.futures.Future[T] = concurrent.futures.Future()

        def wrapper() -> None:
            try:
                future.set_result(function())
            except BaseException as error:
                future.set_exception(error)

        loop.call_soon_threadsafe(wrapper)
        return future.result(timeout)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._thread_id = threading.current_thread().ident
        self._started.set()
        try:
            loop.run_forever()
        finally:
            loop.close()


def _result_text(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return repr(value)
    except Exception:
        return str(value)


def _error_text(error: BaseException) -> str:
    return "".join(traceback.format_exception(type(error), error, error.__traceback__))
