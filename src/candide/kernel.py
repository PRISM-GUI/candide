from __future__ import annotations

import asyncio
import concurrent.futures
import ctypes
import io
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from IPython.core.completer import provisionalcompleter
from IPython.core.displayhook import DisplayHook
from IPython.core.interactiveshell import InteractiveShell
from traitlets import Type
from traitlets.config import Config

from candide.core.core import Core

T = TypeVar("T")


@dataclass(frozen=True)
class CellResult:
    stdout: str
    stderr: str
    result: str | None
    error: str | None


class _QuietDisplayHook(DisplayHook):
    """Keeps the value (CellResult.result) without also printing "Out[n]:" to stdout."""

    def write_output_prompt(self) -> None:
        pass

    def write_format_data(self, format_dict, md_dict=None) -> None:
        pass


class _Shell(InteractiveShell):
    displayhook_class = Type(_QuietDisplayHook)

    def enable_gui(self, gui: str | None = None) -> None:
        pass


_CAPTURES: dict[int, tuple[io.StringIO, io.StringIO]] = {}
_CAPTURES_LOCK = threading.Lock()


class _ThreadStream:
    """Routes writes by the kernel thread into the running cell's buffer."""

    def __init__(self, fallback, index: int):
        self._fallback = fallback
        self._index = index

    def write(self, text: str) -> int:
        with _CAPTURES_LOCK:
            capture = _CAPTURES.get(threading.get_ident())
        if capture is None:
            return self._fallback.write(text)
        return capture[self._index].write(text)

    def flush(self) -> None:
        if not _capturing():
            self._fallback.flush()

    def isatty(self) -> bool:
        # Not a terminal while a cell runs: pydoc's help then prints here instead of
        # starting a pager in the terminal the IDE was started from.
        return False if _capturing() else self._fallback.isatty()

    def fileno(self) -> int:
        return _no_descriptor() if _capturing() else self._fallback.fileno()

    def __getattr__(self, name: str):
        return getattr(self._fallback, name)


class _ThreadStdin:
    """Stdin for the kernel thread: the console has no input, so a cell reading it (input(),
    help()) gets the end of input at once instead of waiting on the IDE's terminal."""

    def __init__(self, fallback):
        self._fallback = fallback

    def readline(self, size: int = -1) -> str:
        return "" if _capturing() else self._fallback.readline(size)

    def read(self, size: int = -1) -> str:
        return "" if _capturing() else self._fallback.read(size)

    def isatty(self) -> bool:
        return False if _capturing() else self._fallback.isatty()

    def fileno(self) -> int:
        # input() reads a terminal's descriptor itself, past readline(), when it finds one.
        return _no_descriptor() if _capturing() else self._fallback.fileno()

    def __getattr__(self, name: str):
        return getattr(self._fallback, name)


def _no_descriptor() -> int:
    raise io.UnsupportedOperation("the console has no file descriptor")


def _capturing() -> bool:
    with _CAPTURES_LOCK:
        return threading.get_ident() in _CAPTURES


def _install_streams() -> None:
    if isinstance(sys.stdout, _ThreadStream):
        return
    sys.stdout = _ThreadStream(sys.stdout, 0)
    sys.stderr = _ThreadStream(sys.stderr, 1)
    sys.stdin = _ThreadStdin(sys.stdin)


# Not saved: the file is the user's own IPython's, which takes it for corrupt and moves it away when
# several windows open it at once.
_OWN_HISTORY = Config(HistoryManager={"enabled": False})


def _create_shell(core: Core) -> InteractiveShell:
    _Shell.clear_instance()
    shell = _Shell.instance(colors="linux", autocall=0, config=_OWN_HISTORY)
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
        self._running = False
        self._running_lock = threading.Lock()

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
        with self._running_lock:
            if not self._running:
                return
            thread_id = self._thread_id
            if thread_id is None:
                return
            ctypes.pythonapi.PyThreadState_SetAsyncExc(
                ctypes.c_ulong(thread_id), ctypes.py_object(KeyboardInterrupt)
            )

    def _execute(self, code: str) -> CellResult:
        _install_streams()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with self._running_lock:
            self._running = True
        try:
            with _CAPTURES_LOCK:
                _CAPTURES[threading.get_ident()] = (stdout, stderr)
            try:
                execution = self._shell.run_cell(code)
            finally:
                with _CAPTURES_LOCK:
                    _CAPTURES.pop(threading.get_ident(), None)
        finally:
            with self._running_lock:
                self._running = False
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
            while True:
                try:
                    loop.run_forever()
                except KeyboardInterrupt:
                    continue
                break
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
