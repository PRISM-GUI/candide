"""An adapter that is a server Candide calls (js-debug): told where to listen, "{server}" in its command. One connection
starts the program; for each process of it the server asks for one more ("startDebugging"), where that process is debugged.
A session sees one adapter: the numbers of a process (threads, frames, variables) are made its own here."""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import re
import socket
import tempfile
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from itertools import zip_longest

from candide.dap.client import CALL_SECONDS, DapClient, is_from
from candide.dap.connection import Connection, DapError

_LOGGER = logging.getLogger(__name__)
SERVER = "{server}"
_LISTENS = re.compile(rb"listening at (?P<where>.+?)\s*$")
_ANSWER_SECONDS = 30.0
_FAR = 1 << 40  # between the numbers of two processes
_MOVES = ("continue", "next", "stepIn", "stepOut")
_OF_A_PROCESS = ("threadId", "frameId", "variablesReference")
_KIND = {"type": "pwa-node", "request": "launch"}  # js-debug reads them in the arguments, too
_TARGET = "__pendingTargetId"  # what js-debug calls a process that waits to be debugged
_NOISE = {"Debugger attached.\n", "Waiting for the debugger to disconnect...\n"}  # node's, for each process
_PROVISIONAL = "breakpoint.provisionalBreakpoint"  # no words: the file is not loaded yet


class _Process:
    """One process of the program."""

    def __init__(self, number: int, connection: Connection):
        self.number = number
        self.connection = connection
        self.waits = threading.Event()  # to be told the breakpoints
        self.told = False
        self.asked: dict[int, tuple[str, int]] = {}  # its number of a breakpoint -> (file, line)
        self.stop: dict | None = None  # what it said of the stop it is in

    def outer(self, number: int) -> int:
        return self.number * _FAR + number


class ServerClient(DapClient):
    def __init__(self, argv: list[str], cwd: pathlib.Path, env: dict[str, str] | None, on_event, on_closed, on_request=None):
        self._place = tempfile.TemporaryDirectory(prefix="candide-dap-", ignore_cleanup_errors=True)
        # A socket in a folder of the user's own, where there are some: anybody on the machine may call a port, and js-debug
        # starts what it is asked to.
        where = str(pathlib.Path(self._place.name) / "s") if hasattr(socket, "AF_UNIX") else "0"
        self._said = on_event
        self._answers = on_request
        self._state = threading.Lock()  # around what follows
        self._processes: dict[int, _Process] = {}
        self._met = 0
        self._wanted: dict[tuple[str, str], dict] = {}  # what a new process is told: (command, file) -> arguments
        self._own: dict[tuple[str, int], int] = {}  # (file, line) -> the breakpoint's number, as the session knows it
        self._shown: int | None = None  # the process whose stop the session shows
        self._client: dict = {}
        self._in_terminal = False
        self._work = ThreadPoolExecutor(thread_name_prefix="candide-dap")
        super().__init__([word.replace(SERVER, where) for word in argv], cwd, env, self._program_said, on_closed, self._asks)

    def close(self, grace: float = 2.0) -> None:
        super().close(grace)
        self._work.shutdown(wait=False, cancel_futures=True)
        self._place.cleanup()

    # Reaching the server

    def _streams(self):
        self._where = self._listening_at()
        self._draining(self.process.stdout)
        return self._call()

    def _listening_at(self) -> str:
        too_long = threading.Timer(CALL_SECONDS, self.process.kill)
        too_long.start()
        try:
            for line in self.process.stdout:
                if found := _LISTENS.search(line):
                    return os.fsdecode(found["where"])
        finally:
            too_long.cancel()
        raise OSError("the debug adapter did not start")

    def _call(self):
        if os.path.isabs(self._where):
            called = socket.socket(socket.AF_UNIX)
            called.connect(self._where)
        else:
            host, _, port = self._where.rpartition(":")
            called = socket.create_connection((host, int(port)), CALL_SECONDS)
            called.settimeout(None)
        with called:  # the files keep it open
            if not os.path.isabs(self._where) and not is_from(self.process.pid, called.getpeername()):
                raise OSError("somebody else listens in place of the debug adapter")
            return called.makefile("rb"), called.makefile("wb")

    # What the session asks

    def request(self, command: str, arguments: dict | None = None) -> Future:
        arguments = arguments or {}
        if command == "initialize":
            self._client = {**arguments, "supportsStartDebuggingRequest": True}
            return _then(super().request(command, self._client), lambda body: {**body, "supportsRestartRequest": False})
        if command == "launch":
            return super().request(command, {**arguments, **_KIND})
        if command in ("setBreakpoints", "setExceptionBreakpoints"):
            return self._later(self._tell_all, command, arguments)
        if command == "threads":
            return self._later(self._threads)
        if (key := next((key for key in _OF_A_PROCESS if key in arguments), None)) is None:
            return super().request(command, arguments)
        return self._ask_process(command, key, arguments)

    def _later(self, job, *args) -> Future:
        """For what waits for several answers."""
        try:
            return self._work.submit(job, *args)
        except RuntimeError:  # it was closed
            return _failed("the debug adapter has ended")

    def _ask_process(self, command: str, key: str, arguments: dict) -> Future:
        number, inner = divmod(arguments[key], _FAR)
        with self._state:
            process = self._processes.get(number)
            shown = self._processes.get(self._shown)
        if process is None:
            return _failed("that process has ended")
        if command in _MOVES:
            process.stop = self._shown = None
        answer = process.connection.request(command, {**arguments, key: inner})
        if command == "continue":
            self._others_go_on(process, shown)
        return _then(answer, lambda body: _outer(command, body, process))

    def _others_go_on(self, process: _Process, shown: _Process | None) -> None:
        """To continue from the stop that is shown is for the whole program: a process that waits at another breakpoint would
        wait for ever. From another one, the stop that is shown stays."""
        if shown is not None and shown is not process and (stop := shown.stop) is not None:
            self._show_stop(shown, stop)
            return
        with self._state:
            waiting = [(each, each.stop) for each in self._processes.values() if each.stop is not None]
        for other, stop in waiting:
            other.stop = None
            other.connection.request("continue", {"threadId": stop["threadId"]})

    def _threads(self) -> dict:
        with self._state:
            asked = [(process, process.connection.request("threads", {})) for process in self._processes.values() if process.told]
        found = []
        for process, answer in asked:
            with contextlib.suppress(DapError, TimeoutError):
                found += [{**thread, "id": process.outer(thread["id"])} for thread in answer.result(_ANSWER_SECONDS).get("threads", [])]
        return {"threads": found}

    # Breakpoints: told to the server, which keeps them, and to each process, which knows whether they hold

    def _tell_all(self, command: str, arguments: dict) -> dict:
        path = (arguments.get("source") or {}).get("path", "")
        with self._state:
            self._wanted[command, path] = arguments
            told = [process for process in self._processes.values() if process.told]
            asked = [(process, process.connection.request(command, arguments)) for process in told]
        body = super().request(command, arguments).result(_ANSWER_SECONDS)
        if command != "setBreakpoints":
            return body
        lines = [entry["line"] for entry in arguments["breakpoints"]]
        answers = [{key: value for key, value in each.items() if value != _PROVISIONAL} for each in body.get("breakpoints", [])]
        with self._state:
            self._own = {place: number for place, number in self._own.items() if place[0] != path}
            self._own |= {(path, line): answer["id"] for line, answer in zip(lines, answers) if "id" in answer}
        for process, answer in asked:
            with contextlib.suppress(DapError, TimeoutError):
                held = self._note_breakpoints(process, path, lines, answer.result(_ANSWER_SECONDS))
                answers = [_best(own, one) for own, one in zip_longest(answers, held[: len(answers)], fillvalue={})]
        return {**body, "breakpoints": answers}

    def _note_breakpoints(self, process: _Process, path: str, lines: list[int], body: dict) -> list[dict]:
        held = body.get("breakpoints", [])
        process.asked |= {each["id"]: (path, line) for line, each in zip(lines, held) if "id" in each}
        return held

    def _breakpoint_changed(self, process: _Process, body: dict) -> None:
        held = body.get("breakpoint") or {}
        own = self._own.get(process.asked.get(held.get("id")))
        if held.get("verified") and own is not None:  # else it may hold in another process
            self._said("breakpoint", {**body, "breakpoint": {**held, "id": own}})

    # What the adapter says and asks

    def _program_said(self, name: str, body: dict) -> None:
        if name != "output" or body.get("output") not in _NOISE:
            self._said(name, body)

    def _asks(self, command: str, arguments: dict) -> dict:
        if command == "startDebugging":
            self._new_process(arguments)
            return {}
        if self._answers is None:
            raise DapError("not supported")
        answer = self._answers(command, arguments)
        self._in_terminal = self._in_terminal or command == "runInTerminal"
        return answer

    def _new_process(self, arguments: dict) -> None:
        """Only of the program that was started: another thing to launch, which the same words could ask for, is not passed on."""
        target = (arguments.get("configuration") or {}).get(_TARGET)
        if not isinstance(target, str) or not self._client:
            raise DapError("only a process of the program is debugged")
        with self._state:
            self._met += 1
            connection = Connection(
                lambda name, body: self._process_said(process, name, body), lambda: self._process_ended(process), self._process_asks
            )
            process = self._processes[self._met] = _Process(self._met, connection)
        connection.open(self._call)
        threading.Thread(target=self._start, args=(process, target), daemon=True).start()

    def _process_asks(self, command: str, arguments: dict) -> dict:
        if command != "startDebugging":
            raise DapError("not supported")
        self._new_process(arguments)
        return {}

    def _start(self, process: _Process, target: str) -> None:
        ask = process.connection.request
        try:
            ask("initialize", self._client).result(_ANSWER_SECONDS)
            ask("launch", {**_KIND, _TARGET: target})
            if not process.waits.wait(_ANSWER_SECONDS):
                raise DapError("a process of the program could not be debugged")
            with self._state:  # what is changed from here on is told to it too
                process.told = True
                asked = [(arguments, ask(command, arguments)) for (command, _path), arguments in self._wanted.items()]
            for arguments, answer in asked:
                if "source" in arguments:
                    self._note_breakpoints(process, arguments["source"]["path"], [each["line"] for each in arguments["breakpoints"]], answer.result(_ANSWER_SECONDS))
            ask("configurationDone", {}).result(_ANSWER_SECONDS)
        except (DapError, TimeoutError):
            _LOGGER.debug("a process was not debugged", exc_info=True)

    def _process_said(self, process: _Process, name: str, body: dict) -> None:
        if name == "initialized":
            process.waits.set()
        elif name == "stopped":
            process.stop = {"threadId": 0, **body}
            self._show_stop(process, process.stop)
        elif name == "continued":
            process.stop = None
            if self._shown == process.number:
                self._shown = None
                self._said(name, {"threadId": process.outer(body.get("threadId", 0)), "allThreadsContinued": False})
        elif name == "breakpoint":
            self._breakpoint_changed(process, body)
        elif name == "output":
            self._program_said(name, body)
        elif name == "terminated":
            self._process_ended(process)

    def _show_stop(self, process: _Process, stop: dict) -> None:
        self._shown = process.number
        self._said("stopped", {**stop, "threadId": process.outer(stop["threadId"]), "allThreadsStopped": False})

    def _process_ended(self, process: _Process) -> None:
        with self._state:
            if self._processes.pop(process.number, None) is None:
                return
            left = list(self._processes.values())
        self._show_another(process, left)
        if not left and self._in_terminal:  # the server does not know that its program is over
            self._said("terminated", {})

    def _show_another(self, ended: _Process, left: list[_Process]) -> None:
        """One that still waits at a breakpoint is not to be forgotten."""
        if self._shown not in (None, ended.number):
            return
        was_shown, self._shown = self._shown is not None, None
        if (waiting := next(((process, process.stop) for process in left if process.stop is not None), None)) is not None:
            self._show_stop(*waiting)
        elif was_shown:
            self._said("continued", {"allThreadsContinued": True})


def _best(own: dict, of_process: dict) -> dict:
    """A breakpoint that holds in one process holds; its number stays the one the session knows."""
    return {**of_process, "id": own["id"]} if of_process.get("verified") and "id" in own else own


def _outer(command: str, body: dict, process: _Process) -> dict:
    """An answer of `process` with the numbers a session can ask for."""
    if command == "stackTrace":
        return {**body, "stackFrames": [{**frame, "id": process.outer(frame["id"])} for frame in body.get("stackFrames", [])]}
    if command in ("scopes", "variables"):
        return {**body, command: [_with_far_variables(each, process) for each in body.get(command, [])]}
    return _with_far_variables(body, process)


def _with_far_variables(held: dict, process: _Process) -> dict:
    """0 stays: it says that there are none."""
    return {**held, "variablesReference": process.outer(held["variablesReference"])} if held.get("variablesReference") else held


def _then(answer: Future, change: Callable[[dict], dict]) -> Future:
    changed: Future = Future()

    def done(answered: Future) -> None:
        try:
            changed.set_result(change(answered.result()))
        except Exception as error:
            changed.set_exception(error)

    answer.add_done_callback(done)
    return changed


def _failed(why: str) -> Future:
    failed: Future = Future()
    failed.set_exception(DapError(why))
    return failed
