"""One debug session: the adapter's start-up, the breakpoints it is given, and what each stop
shows. Runs on its own thread; it reports through `on_state` and `on_output` from there."""

import base64
import contextlib
import dataclasses
import logging
import pathlib
import re
import signal
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from types import MappingProxyType

from candide.core.ansi import with_colours
from candide.core.breakpoints import Breakpoint, Breakpoints
from candide.core.debugger import MOST_LISTED, DebugState, EvalResult, Frame, Scope, ThreadInfo, Variable
from candide.core.exception_filters import MAX_ID, ExceptionFilter, ExceptionFilters
from candide.core.debug_adapters import is_server
from candide.dap import instructions
from candide.dap.client import DapClient
from candide.dap.connection import AdapterEnded, DapError
from candide.dap import arm_fault, lock_waits, looks, typed, value_table
from candide.dap.memory import ProgramMemory
from candide.dap.only_reads import WHY_NOT, breakpoint_only_reads, only_reads
from candide.dap.server_client import ServerClient

_LOGGER = logging.getLogger(__name__)

_MOST_WAITING = 200  # threads whose stack is read to find one worth showing
_TIMEOUT = 30.0  # a first launch loads a lot
_CONNECTED_IN = 60.0  # a kernel is ready before it is asked to
_STOP_GRACE = 2.0
_THROWN_TIMEOUT = 5.0  # it calls `what()` of the program, before the stop is said
_TOLD_GRACE = 3.0  # between the answer to the launch and the program's events
_LEAVE_GRACE = 6.0  # gdb waits 5 s for what it started, as the server of a board, to end
_FRAMES = 50
_EXCEPTION_CHARS = 120
_MAX_FILTERS = 50
_NOT_OFFERED = ("Ada ",) if sys.platform == "darwin" else ("Ada ", "Objective-C ")  # exceptions of languages nobody has here
_INTERRUPTED = "<signal handler called>"  # gdb's name for what is between an interrupt and what it interrupted
_LLDB_SIGNAL = re.compile("^(signal: )?signal (?=SIG)")
_SIGNALS = {
    "SIGSEGV": "it used memory that is not its own",
    "EXC_BAD_ACCESS": "it used memory that is not its own",  # as a Mac says it: "EXC_BAD_ACCESS (code=1, address=0x0)"
    "SIGBUS": "it used memory in a way the processor refuses",
    "SIGABRT": "it ended itself: see what it printed",
    "SIGFPE": "a calculation without a result, as a division by zero",
    "SIGILL": "the processor does not know this instruction",
}
_OF_WINDOWS = {  # its exceptions, by what gdb and the documentation of Windows call their code
    0xC0000005: "SIGSEGV", 0xC00000FD: "SIGSEGV", 0x80000002: "SIGBUS", 0xC0000409: "SIGABRT", 0xC000001D: "SIGILL",
    **dict.fromkeys(range(0xC000008D, 0xC0000096), "SIGFPE"),
}
_MOVES = {"continue": "Continue", "next": "Step over", "stepIn": "Step into", "stepOut": "Step out"}
_SETTLED = 1.5  # seconds after which the breakpoints of a program that starts are known to be in it or not
_NOWHERE = "no breakpoint is in the program so far: is it built with debug information (the build type debug), and from these files?"
# What gdb writes when the system, or a container, does not let it trace the program it starts.
_REFUSED_TRACING = ("Could not trace the inferior process", "ptrace: Operation not permitted")
_NO_TRACING_SAID = (
    "The system does not let the debugger trace the program: in a container, allow ptrace "
    "(podman or docker: --cap-add=SYS_PTRACE)"
)
# gdb is told the breakpoints before it reads the program, and says so of each, though it finds them a moment later.
_WAITS_FOR_THE_PROGRAM = re.compile(r"\W*(?:No source file named .*\.|Function \".*\" not defined\.|Breakpoint \d+ \(.*\) pending\.)\n")
# What a breakpoint may hold, the capability that lets the adapter take it, and how to say it
_EXTRAS = (
    ("condition", "condition", "supportsConditionalBreakpoints", "conditional breakpoints"),
    ("hit_condition", "hitCondition", "supportsHitConditionalBreakpoints", "hit counts"),
    ("log_message", "logMessage", "supportsLogPoints", "log points"),
)
_CLIENT = {
    "clientID": "candide",
    "adapterID": "candide",
    "linesStartAt1": True,
    "columnsStartAt1": True,
    "pathFormat": "path",
    "supportsVariableType": True,
    "supportsMemoryReferences": True,
}


class DebugSession:
    def __init__(
        self,
        argv: list[str],
        cwd: pathlib.Path,
        env: dict[str, str] | None,
        launch: dict,
        breakpoints: Breakpoints,
        root: pathlib.Path,
        on_state: Callable[[DebugState], None],
        on_output: Callable[[list[str]], None],
        exception_filters: ExceptionFilters | None = None,
        in_terminal: Callable[[list[str], pathlib.Path, dict[str, str]], None] | None = None,
        reads_only: bool = False,
        helper: str = "",
        waits: Callable[[int], None] | None = None,
        stop_at: tuple[str, int] | None = None,
        registers_at: Callable[[int, int], str] = lambda _address, _size: "",
        stops: Mapping[str, Mapping[str, str]] = MappingProxyType({}),
    ):
        """`waits`: told the port of this machine where the adapter waits for the program to connect. `stop_at`: a line to stop at once, as well as
        at the breakpoints. `in_terminal`: starts the program for an adapter that was asked to have it there. `reads_only`: no expression but what
        the user types changes anything, whoever wrote it and when. `registers_at`: what of a board's chip has registers among these bytes. `stops`: the
        functions to stop in, by why the program is in them (see `Debugger.stops`)."""
        self._argv, self._cwd, self._env = looks.command(argv, helper, reads_only), cwd, env
        self._request, given = _launch_request(launch)
        self._arguments = looks.arguments(given, helper, reads_only)
        self._is_crash = "coreFile" in self._arguments  # what is left of a program that ended: nothing runs again
        self._breakpoints = breakpoints
        self._filters = exception_filters or ExceptionFilters()
        self._root = pathlib.Path(root)
        self._on_state = on_state
        self._on_output = on_output
        self._in_terminal = in_terminal
        self._reads_only, self._helper, self._waits = reads_only, helper, waits
        self._work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-debug")
        self._initialized = threading.Event()
        self._ended = threading.Event()
        self._halted = threading.Event()  # the last stop was said
        self._client: DapClient | None = None
        self._thread: int | None = None
        self._exit_code: int | None = None
        self._state = DebugState()
        self._stops = 0
        self._starts_a_program = helper in ("gdb", "lldb") and self._request == "launch"
        self._nowhere_said = False
        self._traced = False  # it stopped the program once: what is said of tracing after that is the program's own
        self._tracing_refused = False  # the debugger said the system refuses to trace the program
        self._program_seen = threading.Event()  # the adapter said which program it has
        self._program_started = False  # in a terminal, for an adapter that asked
        self._program_ended = False  # the adapter said the program is over: its exit is no crash
        self._status_lock = threading.RLock()
        self._output_lock = threading.Lock()
        self._partial = ""  # the end of the output so far that has no newline yet
        self._capabilities: dict = {}
        self._unsupported_said: set[str] = set()
        self._held_notes: list[str] = []  # said once the status stops saying "Starting"
        self._sizes: dict[int, tuple[int, int]] = {}  # of the values one can expand, by reference: named and numbered ones in each
        self._stopped_threads: set[int] = set()  # the threads known to be stopped, whichever stop said so
        self._sent: dict[str, dict] = {}  # the last request of each file, to send none twice
        self._asked: dict[int, tuple[str, int]] = {}  # an adapter's breakpoint id -> (file, line)
        self._sent_filters: list[str] | None = None  # the filters the adapter has, to send none twice
        self._stops_in = stops
        self._sent_stops: list[str] = []  # those of `stops` the adapter has
        self._stop_ids: dict[int, str] = {}  # an adapter's breakpoint id -> why the program is in that function
        self._memory = ProgramMemory(self, helper, lambda ability: self._capabilities.get(ability), registers_at)
        self._temporary = stop_at  # run to cursor's breakpoint: never saved or shown

    @property
    def ended(self) -> bool:
        return self._ended.is_set()

    @property
    def adapter_gone(self) -> bool:
        return self._client is not None and self._client.process.poll() is not None

    def start(self) -> None:
        """Starts the adapter at once, under the lock `stop` takes: a stop is either before (and
        nothing starts) or after (and ends the adapter), never in between."""
        with self._status_lock:
            if self._ended.is_set():
                return
            try:
                kind = ServerClient if is_server(self._argv) else DapClient
                self._client = kind(
                    self._argv, self._cwd, self._env, self._event, self._adapter_closed, self._asked_for
                )
            except OSError as error:
                self._fail(str(error))
                return
        self._publish("starting", "Starting the debugger…")
        self._submit(self._starting)

    def set_breakpoints(self, path: str) -> None:
        """Tells the adapter `path`'s breakpoints as they are now."""
        if self._is_crash:
            return
        self._submit(self._job, "Breakpoints", self._send_breakpoints, path)

    def set_exception_filters(self) -> None:
        """Tells the adapter which exception filters are on now."""
        self._submit(self._job, "Exception breakpoints", self._send_exception_filters)

    def run_to(self, path: str, line: int) -> bool:
        """Continues until `line` (0-based) of `path`: a breakpoint of the session's own, dropped
        at the next stop, whatever it is. False when not paused."""
        with self._status_lock:
            if self._state.status != "paused" or self._thread is None:
                return False
        self._submit(self._job, "Run to cursor", self._run_to, path, line)
        return True

    def restart(self) -> bool:
        """Asks the adapter to restart the program; False when it cannot (the owner then starts
        a new session)."""
        if self._client is None or self._ended.is_set() or not self._capabilities.get("supportsRestartRequest"):
            return False
        self._submit(self._job, "Restart", self._restart)
        return True

    def resume(self, thread: int | None = None) -> bool:
        return self._move("continue", thread)

    def step_over(self, thread: int | None = None, by_instruction: bool = False) -> bool:
        return self._move("next", thread, by_instruction)

    def step_into(self, thread: int | None = None, by_instruction: bool = False) -> bool:
        return self._move("stepIn", thread, by_instruction)

    def step_out(self, thread: int | None = None) -> bool:
        return self._move("stepOut", thread)

    def pause(self) -> bool:
        if self._client is None or self._ended.is_set():
            return False
        self._submit(self._job, "Pause", self._pause)
        return True

    def stop(self) -> None:
        """Ends the adapter, and the program unless it was attached to. Idempotent; any thread but the session's own."""
        if not self._begin_end():
            return
        client = self._client
        if client is not None:
            client.note_started()
            try:
                if self._request == "attach" and self._state.status == "running" and self._waits is None:
                    self._hold()
                client.request("disconnect", {"terminateDebuggee": self._request == "launch"}).result(_STOP_GRACE)
                if self._request == "attach":
                    client.wait_gone(_LEAVE_GRACE)
            except Exception:
                _LOGGER.debug("disconnect did not complete", exc_info=True)
            client.close()
        self._publish("ended", "Debug stopped")
        self._work.shutdown(wait=False, cancel_futures=True)

    def _hold(self) -> None:
        """gdb 18 does not leave a board whose program runs."""
        self._halted.clear()
        self._pause()
        self._halted.wait(_STOP_GRACE)

    def _submit(self, job, *args) -> None:
        try:
            self._work.submit(job, *args)
        except RuntimeError:  # the session has ended and shut its worker down
            pass

    def scopes(self, frame_id: int) -> Future:
        return mapped(
            self._ask("scopes", {"frameId": frame_id}),
            lambda body: [Scope(scope["name"], scope.get("variablesReference", 0)) for scope in body["scopes"]],
        )

    def variables(self, ref: int, most: int = MOST_LISTED) -> Future:
        """The first MOST_LISTED: lldb-dap reads a long array one value at a time, for minutes. gdb up to 17.1 fails when it is asked
        for more than there are. delve lists 64 of any value, and up to `most` when it is asked for them by their numbers."""
        asked = {"variablesReference": ref}
        first = _or_else(self._ask("variables", {**asked, "start": 0, "count": MOST_LISTED}), lambda: self._ask("variables", asked))
        return mapped(_then(first, lambda body: self._the_rest(ref, body["variables"][:MOST_LISTED], most)), lambda listed: [*map(self._variable, listed)])

    def _the_rest(self, ref: int, listed: list[dict], most: int) -> Future | list[dict]:
        named, indexed = self._sizes.get(ref, (0, 0))
        start, wanted = len(listed) - named, min(indexed, most)
        if len(listed) >= MOST_LISTED or not 0 < start < wanted or any(value_table.is_part(each["name"]) for each in listed):
            return listed
        asked = self._ask("variables", {"variablesReference": ref, "filter": "indexed", "start": start, "count": wanted - start})
        return _or_else(mapped(asked, lambda body: [*listed, *body["variables"]]), lambda: _done(listed))

    def _variable(self, said: dict) -> Variable:
        value = said.get("value") or said.get("type", "")  # gdb gives none for a struct
        path = looks.path(said.get("evaluateName", ""), self._helper)
        return Variable(said["name"], value, looks.kind(said.get("type", "")), said.get("variablesReference", 0), path, self._size(said))

    def _size(self, said: dict) -> int:
        if ref := said.get("variablesReference", 0):
            self._sizes[ref] = said.get("namedVariables") or 0, said.get("indexedVariables") or 0
        return said.get("indexedVariables") or 0

    def frames(self, thread: int) -> Future:
        return mapped(
            self._ask("stackTrace", {"threadId": thread, "startFrame": 0, "levels": _FRAMES}),
            lambda body: tuple(self._frame(entry, thread) for entry in body.get("stackFrames", [])),
        )

    def read_memory(self, address: int, count: int) -> Future:
        """The bytes there, fewer when some cannot be read."""
        return mapped(
            self._ask("readMemory", {"memoryReference": hex(address), "count": count}), lambda body: base64.b64decode(body.get("data", ""))
        )

    def evaluate(self, expression: str, frame_id: int, context: str) -> Future:
        """"typed" is what the user types: with `reads_only`, all else but a "repl" only reads, and "hover" has the adapter see to it too."""
        if context == "typed":
            if self._helper == "gdb":
                return self.answering(typed.value_or_command, self, expression, frame_id)
            context = "repl"
        elif context == "print":  # for typed.py: a value as gdb's own console shows it, whole
            return mapped(
                self._ask("evaluate", {"expression": f"print -- {expression}", "frameId": frame_id, "context": "repl"}),
                lambda body: EvalResult(typed.value_of(body.get("result", "")), "", 0),
            )
        if self._reads_only and context != "repl":
            if not only_reads(expression):
                return _failed(ValueError(WHY_NOT))
            context = "hover"
        return mapped(
            self._ask("evaluate", {"expression": looks.asked(expression, self._helper), "frameId": frame_id, "context": context}),
            lambda body: EvalResult(body.get("result", ""), body.get("type", ""), body.get("variablesReference", 0), self._size(body)),
        )

    @property
    def has_memory(self) -> bool:
        return self._helper in ("gdb", "lldb")

    @property
    def watched(self) -> tuple[str, ...]:
        return self._memory.watched

    def memory(self, expression: str, count: int, frame_id: int) -> Future:
        return self.answering(self._memory.read, expression, count, frame_id)

    @property
    def steps_by_instruction(self) -> bool:
        return bool(self._capabilities.get("supportsSteppingGranularity"))

    @property
    def has_instructions(self) -> bool:
        return bool(self._capabilities.get("supportsDisassembleRequest"))

    def instructions(self, frame: Frame, before: int, after: int) -> Future:
        """Those round where `frame` is: `before` of them above it, `after` below."""
        return self.answering(instructions.around, self, self._helper, frame, before, after, self._display)

    def stop_on_change(self, expression: str, on: bool, frame_id: int) -> Future:
        return self.answering(self._memory.watch if on else self._memory.unwatch, expression, frame_id)

    def set_value(self, expression: str, value: str, frame_id: int, holder: int = 0, name: str = "") -> Future:
        """The value the debugger says once it is set. `holder`: the reference of the container the value is in, and `name`: the name the
        adapter gave it there (0 and "" for an expression)."""
        if self._is_crash:
            return _failed(ValueError("this program has ended: its values cannot be changed"))
        return self.answering(self._set_value, expression, value, frame_id, holder, name)

    def waits(self, threads: tuple[ThreadInfo, ...], is_wanted: Callable[[], bool]) -> Future:
        """What each of them waits for, as a tuple of Wait; `is_wanted`: False once the program went on."""
        return self.answering(lock_waits.read, self, self._helper, self._root, threads, is_wanted)

    def answering(self, job, *args) -> Future:
        """What `job` returns, which waits for the debugger more than once."""
        try:
            return self._work.submit(job, *args)
        except RuntimeError:
            return _failed(RuntimeError("the program has ended"))

    def write_value(self, expression: str, frame_id: int, path: pathlib.Path) -> str:
        if self._reads_only and not only_reads(expression):
            raise ValueError(WHY_NOT)
        if self._helper == "gdb" or (self._helper and not self._reads_only):
            command = value_table.command(self._helper, expression, path, self._reads_only)
            try:
                return value_table.answer(self.evaluate(command, frame_id, "repl").result(value_table.PATIENCE).value)
            except value_table.NoHelper:  # an lldb or a gdb made without Python
                _LOGGER.info("the %s debugger did not run its helper", self._helper, exc_info=True)
        return value_table.listed(self, expression, frame_id, path)

    def ask(self, command: str, arguments: dict) -> Future:
        """A request of the protocol that has no method here."""
        return self._ask(command, arguments)

    def _ask(self, command: str, arguments: dict) -> Future:
        if self._client is None:
            failed: Future = Future()
            failed.set_exception(DapError("not started"))
            return failed
        return self._client.request(command, arguments)

    def _starting(self) -> None:
        """The start-up: a failure of any of its steps ends the session."""
        try:
            self._start()
        except AdapterEnded:
            self._died()
        except Exception as error:
            _LOGGER.debug("debug start failed", exc_info=True)
            self._fail(str(error) or type(error).__name__)

    def _job(self, what: str, job, *args) -> None:
        """Any later work: a failure is reported and the session goes on."""
        try:
            job(*args)
        except Exception as error:
            _LOGGER.debug("debug job failed", exc_info=True)
            self._note(f"{what} failed: {error}")

    def _start(self) -> None:
        client = {**_CLIENT, "supportsRunInTerminalRequest": self._in_terminal is not None}
        self._capabilities = self._client.request("initialize", client).result(_TIMEOUT)
        if not self._capabilities.get("supportsFunctionBreakpoints") or self._is_crash:
            self._stops_in = {}
        own = [ExceptionFilter(why, each["label"], True) for why, each in self._stops_in.items()]
        self._filters.offer([*own, *_offered_filters(self._capabilities)])
        launched = self._client.request(self._request, self._arguments)
        launched.add_done_callback(lambda _future: self._initialized.set())  # a refusal ends the wait
        if not self._initialized.wait(_TIMEOUT if self._waits is None else _CONNECTED_IN):
            raise DapError("the debug adapter did not start")
        if launched.done():
            launched.result()
        for path in [] if self._is_crash else dict.fromkeys([*self._breakpoints.paths(), *([self._temporary[0]] if self._temporary else [])]):
            self._send_breakpoints(path)
        self._send_exception_filters()
        self._client.request("configurationDone").result(_TIMEOUT)
        self._publish("running", "Running")
        for text in self._held_notes:
            self._note(text)
        self._held_notes.clear()
        launched.add_done_callback(lambda _future: self._submit(self._launch_answered, launched))
        if self._starts_a_program:
            later = threading.Timer(_SETTLED, self._submit, (self._say_if_nowhere,))
            later.daemon = True
            later.start()

    def _launch_answered(self, launched: Future) -> None:
        error = launched.exception()
        if isinstance(error, DapError) and not isinstance(error, AdapterEnded):
            too_old = self._is_crash and "requires either" in str(error)
            self._fail("this gdb does not read what is left of a crash: a newer one does, or lldb" if too_old else str(error))
        elif error is None and self._request == "attach" and "target" in self._arguments and not self._program_seen.wait(_TOLD_GRACE):
            # gdb 16 says nothing else of it, and gdb 18 may answer first
            self._fail("the debugger did not reach the program: what serves it ended, or did not answer")

    def _asked_for(self, command: str, arguments: dict) -> dict:
        """What the adapter wants of the editor: to start the program that is debugged, and nothing else. Reading thread."""
        if command != "runInTerminal" or self._in_terminal is None or self._ended.is_set():
            raise DapError("not supported")
        argv = [str(word) for word in arguments["args"]]
        if self._program_started or not {self._arguments.get("program"), self._arguments.get("runtimeExecutable")} & {*argv}:
            raise DapError("only the program that is debugged is started")
        self._program_started = True
        env = {name: value for name, value in (arguments.get("env") or {}).items() if isinstance(value, str)}
        self._in_terminal(argv, pathlib.Path(arguments.get("cwd") or self._cwd), env)
        return {}

    def _send_exception_filters(self) -> None:
        wanted = self._filters.enabled()
        self._send_stops([why for why in wanted if why in self._stops_in])
        enabled = [each for each in wanted if each not in self._stops_in]
        if enabled == self._sent_filters or all(each.id in self._stops_in for each in self._filters.offered()):
            return
        try:
            self._client.request("setExceptionBreakpoints", {"filters": enabled}).result(_TIMEOUT)
            self._sent_filters = enabled
        except AdapterEnded:
            raise
        except DapError as error:
            self._note(f"Exception breakpoints refused: {error}")

    def _send_stops(self, wanted: list[str]) -> None:
        if wanted == self._sent_stops:
            return
        try:
            places = [{"name": self._stops_in[why]["function"]} for why in wanted]
            answer = self._client.request("setFunctionBreakpoints", {"breakpoints": places}).result(_TIMEOUT)
            self._stop_ids = {each["id"]: why for each, why in zip(answer.get("breakpoints") or [], wanted) if isinstance(each.get("id"), int)}
            self._sent_stops = wanted
        except AdapterEnded:
            raise
        except DapError as error:
            self._note(f"Exception breakpoints refused: {error}")

    def _run_to(self, path: str, line: int) -> None:
        self._drop_temporary()
        self._temporary = (path, line)
        if not self._send_breakpoints(path):
            self._temporary = None
        elif not self._move("continue", None):
            self._drop_temporary()

    def _drop_temporary(self) -> None:
        temporary, self._temporary = self._temporary, None
        if temporary is not None:
            self._send_breakpoints(temporary[0])

    def _drop_temporary_after_stop(self) -> None:
        """The stop is shown already: a failure here must not hide it."""
        try:
            self._drop_temporary()
        except AdapterEnded:
            pass
        except Exception as error:
            _LOGGER.debug("the run to cursor breakpoint could not be dropped", exc_info=True)
            self._note(f"The run to cursor breakpoint was not removed: {error}")

    def _restart(self) -> None:
        self._drop_temporary()
        self._memory.forget()
        previous = self._state
        self._stopped_threads.clear()
        self._program_started, self._program_ended, self._exit_code = False, False, None
        self._publish("running", "Restarting…")
        try:
            self._client.request("restart", {"arguments": self._arguments}).result(_TIMEOUT)
        except (AdapterEnded, TimeoutError):
            raise
        except Exception as error:
            self._show_again(previous, f"Restart failed: {error}")

    def _send_breakpoints(self, path: str) -> bool:
        """False when the adapter refused the request."""
        temporary = [self._temporary[1]] if self._temporary and self._temporary[0] == path else []
        items = self._breakpoints.items(path)
        refused = [line for line, each in items if each.enabled and self._reads_only and not breakpoint_only_reads(each)]
        self._breakpoints.apply_results(path, [(line, False, None, WHY_NOT) for line in refused])
        arguments, unsupported = _breakpoints_request(
            str(self._root / path), [item for item in items if item[0] not in refused], self._capabilities, temporary
        )
        for feature in [each for each in unsupported if each not in self._unsupported_said]:
            self._unsupported_said.add(feature)
            self._announce(f"The debug adapter does not support {feature}: set as plain breakpoints")
        if arguments == self._sent.get(path):
            return True
        try:
            body = self._client.request("setBreakpoints", arguments).result(_TIMEOUT)
        except AdapterEnded:
            raise
        except DapError as error:
            self._note(f"Breakpoints of {path} refused: {error}")
            return False
        self._sent[path] = arguments
        own = {line for line, each in self._breakpoints.items(path) if each.enabled}
        asked = [(entry["line"] - 1, answer) for entry, answer in zip(arguments["breakpoints"], body.get("breakpoints", []))]
        kept = [(line, answer) for line, answer in asked if line in own or not temporary or line != temporary[0]]
        self._verified(path, [line for line, _answer in kept], [answer for _line, answer in kept])
        return True

    def _announce(self, text: str) -> None:
        """In the output, where a later status cannot cover it, and in the status line (after
        "Running" when the session is still starting)."""
        self._deliver([f"debug adapter: {text}"])
        if self._state.status == "starting":
            self._held_notes.append(text)
        else:
            self._note(text)

    def _verified(self, path: str, asked: list[int], answers: list[dict]) -> None:
        """What the adapter said of the breakpoints asked, in the order asked."""
        self._asked = {each: where for each, where in self._asked.items() if where[0] != path}
        for line, answer in zip(asked, answers):
            if "id" in answer:
                self._asked[answer["id"]] = (path, line)
        self._breakpoints.apply_results(path, [(line, *_result(line, answer)) for line, answer in zip(asked, answers)])

    def _say_if_nowhere(self) -> None:
        """The program will not stop, and nothing else tells why: gdb and lldb say of a line they do not find only that it waits."""
        own = [each for path in self._breakpoints.paths() for _line, each in self._breakpoints.items(path) if each.enabled]
        if own and not self._stops and not self._nowhere_said and not any(each.verified for each in own):
            self._nowhere_said = True
            self._announce(_NOWHERE)

    def _breakpoint_event(self, body: dict) -> None:
        answer = body.get("breakpoint") or {}
        where = self._asked.get(answer.get("id"))
        if where is None or body.get("reason") not in ("changed", "new"):
            return
        path, line = where
        verified, moved_to, message = _result(line, answer)
        self._breakpoints.apply_results(path, [(line, verified, moved_to, message)])
        self._asked[answer["id"]] = (path, line if moved_to is None else moved_to)

    def _move(self, command: str, thread: int | None, by_instruction: bool = False) -> bool:
        with self._status_lock:
            if self._state.status != "paused" or self._thread is None:
                return False
            if self._is_crash:
                self._note("The program had ended: its variables and its memory are there, but nothing runs again")
                return True
            previous = self._state
            target = thread if self._may_target(thread) else self._thread
        if command == "continue":
            self._stopped_threads.clear()
        self._publish("running", "Running")
        sent = self._client.request(command, _move_arguments(target, by_instruction and self.steps_by_instruction))
        sent.add_done_callback(lambda future: self._move_done(command, previous, future))
        return True

    def _may_target(self, thread: int | None) -> bool:
        """Only a thread the adapter said is stopped can be stepped; the state is the one held."""
        stopped = {each.id for each in self._state.threads if each.stopped}
        return thread is not None and (thread in stopped or not self._state.threads)

    def _move_done(self, command: str, previous: DebugState, future: Future) -> None:
        """A refused move: the program is where it was, so the session shows it paused again."""
        error = future.exception()
        if error is None or isinstance(error, AdapterEnded) or self._ended.is_set():
            return
        self._show_again(previous, f"{_MOVES[command]} failed: {error}")
        self._submit(self._job, "Run to cursor", self._drop_temporary)

    def _show_again(self, previous: DebugState, text: str) -> None:
        kept = {name: value for name, value in vars(previous).items() if name not in ("status", "text")}
        self._publish(previous.status, text, **kept)

    def _set_value(self, expression: str, value: str, frame_id: int, holder: int, name: str) -> str:
        """Writes the value in the language of the program, in the way this debugger can."""
        with self._status_lock:
            paused = self._state.status == "paused"
        if not paused:
            raise ValueError("the program is not paused")
        if self._reads_only and not (only_reads(expression) and only_reads(value)):  # what they say is evaluated: a call could do anything
            raise ValueError("on a board, a value is set to names, numbers and operators, without a call")
        ways = [*self._ways_to_set(expression, value, frame_id, holder, name)]
        if not ways:
            raise ValueError("this debugger only changes the values listed in Variables")
        for way in ways[:-1]:  # lldb takes a number there, no word nor sum
            with contextlib.suppress(DapError):
                return way() or value
        return ways[-1]() or value

    def _ways_to_set(self, expression: str, value: str, frame_id: int, holder: int, name: str) -> Iterator[Callable[[], str]]:
        def by(command: str, where: dict) -> Callable[[], str]:
            return lambda: self._ask(command, {**where, "value": value}).result(_TIMEOUT).get("value", "")

        if holder and self._capabilities.get("supportsSetVariable"):
            yield by("setVariable", {"variablesReference": holder, "name": name})
        if self._capabilities.get("supportsSetExpression"):
            yield by("setExpression", {"expression": expression, "frameId": frame_id})
        elif self._helper == "lldb" and not self._reads_only:  # on a board an expression only reads
            yield lambda: self.evaluate(f"{expression} = {value}", frame_id, "watch").result(_TIMEOUT).value

    def _pause(self) -> None:
        """The thread that stopped last, if it is still there."""
        try:
            if self._thread is not None:
                self._client.request("pause", {"threadId": self._thread}).result(_TIMEOUT)
                return
        except AdapterEnded:
            raise
        except DapError:
            _LOGGER.debug("the last thread cannot be paused", exc_info=True)
        if not (threads := self._client.request("threads").result(_TIMEOUT)["threads"]):
            raise DapError("nothing of the program runs yet")
        self._client.request("pause", {"threadId": threads[0]["id"]}).result(_TIMEOUT)

    def _event(self, name: str, body: dict) -> None:
        if name == "initialized":
            self._initialized.set()
        elif name == "debugpyWaitingForServer" and self._waits is not None:
            self._waits(int(body["port"]))
        elif name == "process":
            self._program_seen.set()
        elif name == "stopped":
            self._traced = True
            self._halted.set()
            self._submit(self._job, "Stop", self._stopped, body)
        elif name == "continued":
            if body.get("allThreadsContinued", True):
                self._stopped_threads.clear()
            self._publish("running", "Running")
        elif name == "breakpoint":
            self._submit(self._job, "Breakpoint", self._breakpoint_event, body)
        elif name == "output" and body.get("category") in ("stdout", "stderr", "console"):
            said = body.get("output", "")
            if self._program_seen.is_set() or not _WAITS_FOR_THE_PROGRAM.fullmatch(said):
                self._output_chunk(said)
        elif name == "exited":
            self._program_ended = True
            self._exit_code = body.get("exitCode")
        elif name == "terminated" and not body.get("restart"):
            self._program_ended = True
            self._submit(self._finish)

    def _deliver(self, lines: list[str]) -> None:
        """One delivery at a time, so that lines reach the owner in the order they were made.
        The owner's callback only writes them out: it never calls back into the session."""
        with self._output_lock:
            self._on_output(lines)
        self._help_if_not_tracing(lines)

    def _output_chunk(self, text: str) -> None:
        with self._output_lock:
            *whole, self._partial = (self._partial + text).split("\n")
            lines = [line.removesuffix("\r") for line in whole]
            if lines:
                self._on_output(lines)
        self._help_if_not_tracing(lines)

    def _flush_output(self) -> None:
        with self._output_lock:
            tail, self._partial = self._partial, ""
            if tail:
                self._on_output([tail])
        self._help_if_not_tracing([tail])

    def _help_if_not_tracing(self, lines: list[str]) -> None:
        """The debugger said the system does not let it trace the program: what helps goes in the output once,
        and in the status line until the end says it too."""
        if self._traced or self._tracing_refused or not any(said in line for line in lines for said in _REFUSED_TRACING):
            return
        self._tracing_refused = True
        with self._output_lock:
            self._on_output([_NO_TRACING_SAID])
        self._note(_NO_TRACING_SAID)

    def _adapter_closed(self) -> None:
        if self._ended.is_set():
            return
        self._submit(self._finish if self._program_ended else self._died)

    def _stopped(self, body: dict) -> None:
        if self._ended.is_set():
            return
        self._sizes.clear()
        self._thread = body.get("threadId", self._thread)
        why = next((self._stop_ids[each] for each in body.get("hitBreakpointIds") or [] if each in self._stop_ids), "")
        reason = why or body.get("reason", "")
        threads = self._threads(self._thread, body.get("allThreadsStopped", True))
        self._stopped_threads = {each.id for each in threads if each.stopped}
        try:
            frames, trouble = self._frames(self._thread), ""
            if not frames and reason == "pause":
                self._thread, frames = self._one_that_waits(threads)
        except AdapterEnded:
            raise
        except Exception as error:  # the stop still shows, and can be stepped from
            _LOGGER.debug("the stack could not be read", exc_info=True)
            frames, trouble = (), f": the stack could not be read: {str(error) or type(error).__name__}"
        fault = self._fault_text(frames) or self._thrown_text(frames)
        failed = self._is_crash or reason in ("exception", "signal") or bool(fault or why)
        first = self._first_to_look_at(frames, failed, failed or reason == "pause")
        where = f"{frames[first].path}:{frames[first].line + 1}" if frames and frames[first].path else ""
        exception = fault or (self._exception_text(body, self._thread) if failed and not why else "")
        exception = exception or (self._signal_text(frames[0].id) if (self._is_crash or reason == "signal") and frames else "")
        changed = self._memory.changed(frames[0].id) if frames else ""
        detail = f": {exception or changed}" if exception or changed else ""
        if self._is_crash:
            text = f"Crashed at {where or frames[0].name}{detail}" if frames else f"The crash cannot be shown{trouble}"
        else:
            reason = "" if (changed and not exception) or fault else f" ({reason})"
            text = f"Paused at {where}{reason}{detail}" if where else f"Paused{reason}{detail}{trouble}"
        self._stops += 1
        self._publish("paused", text, frames, self._stops, threads, self._thread, exception, first=first, changed=changed)
        self._drop_temporary_after_stop()

    def _exception_text(self, body: dict, thread: int | None) -> str:
        """"ValueError: boom": what the adapter says of the exception, else what the stopped event says."""
        info: dict = {}
        if thread is not None and self._capabilities.get("supportsExceptionInfoRequest"):
            try:
                answer = self._client.request("exceptionInfo", {"threadId": thread}).result(_TIMEOUT)
                info = answer if isinstance(answer, dict) else {}
            except AdapterEnded:
                raise
            except Exception:
                _LOGGER.debug("the exception could not be read", exc_info=True)
        named = ": ".join(str(each) for each in (info.get("exceptionId"), info.get("description")) if each)
        said = _LLDB_SIGNAL.sub("", named or body.get("text") or body.get("description") or "")
        return _one_line(_with_meaning(said), _EXCEPTION_CHARS)

    def _first_to_look_at(self, frames: tuple[Frame, ...], failed: bool, anywhere: bool) -> int:
        """The first one whose file is there; where the program stopped `anywhere`, not at a place one asked for, the first one of the project:
        it called the library that fails or waits."""
        interrupted = next((at for at, each in enumerate(frames) if each.name == _INTERRUPTED), 0) if failed else 0
        there = [at for at, each in enumerate(frames) if at >= interrupted and each.path and (self._root / each.path).is_file()]
        own = [at for at in there if anywhere and _is_own(frames[at])]
        return next(iter(own or there), 0)

    def _fault_text(self, frames: tuple[Frame, ...]) -> str:
        """Why the processor of a board went into the handler of a fault, "" when it is not in one."""
        if not self._reads_only or all(each.name != _INTERRUPTED for each in frames):
            return ""
        try:
            running = int(self.evaluate("$xpsr", frames[0].id, "hover").result(_TIMEOUT).value) & 0x1FF
            if running not in arm_fault.HANDLERS:
                return ""
            read = [int.from_bytes(self.read_memory(address, 4).result(_TIMEOUT), "little") for address in arm_fault.REGISTERS]
        except AdapterEnded:
            raise
        except Exception:  # not a Cortex-M
            _LOGGER.debug("the fault could not be read", exc_info=True)
            return ""
        return arm_fault.fault_text(*read)

    def _thrown_text(self, frames: tuple[Frame, ...]) -> str:
        """gdb stops where a C++ exception is thrown or caught as at a breakpoint, lldb says "C++ Throw": which one it is, as our helper says it."""
        command = looks.thrown(frames[0].name, self._helper) if frames and not self._reads_only and not self._is_crash else ""
        if not command:
            return ""
        try:
            said = self.evaluate(command, frames[0].id, "repl").result(_THROWN_TIMEOUT).value
        except AdapterEnded:
            raise
        except Exception:
            _LOGGER.debug("the exception could not be read", exc_info=True)
            return ""
        return _one_line(said, _EXCEPTION_CHARS)

    def _signal_text(self, frame: int) -> str:
        """gdb does not say which signal it was, but knows."""
        if number := self._number("$_siginfo.si_signo", frame):
            return _with_meaning(signal.Signals(number).name) if number in {*signal.Signals} else ""
        code = self._number("(unsigned int)$_siginfo.ExceptionCode", frame)
        return _with_meaning(_OF_WINDOWS[code]) if code in _OF_WINDOWS else ""

    def _number(self, expression: str, frame: int) -> int:
        """0 when it cannot be read: the program of a board has no signal."""
        try:
            return int(self.evaluate(expression, frame, "hover").result(_TIMEOUT).value, 0)
        except AdapterEnded:
            raise
        except Exception:
            _LOGGER.debug("%s could not be read", expression, exc_info=True)
            return 0

    def _threads(self, stopped: int | None, all_stopped: bool) -> tuple[ThreadInfo, ...]:
        """Every thread of the program; the stopped one alone when that is all the adapter says."""
        try:
            listed = self._client.request("threads").result(_TIMEOUT)["threads"]
        except AdapterEnded:
            raise
        except Exception:
            _LOGGER.debug("the threads could not be listed", exc_info=True)
            listed = [{"id": stopped, "name": f"Thread {stopped}"}] if stopped is not None else []
        return tuple(
            ThreadInfo(each["id"], each.get("name", ""), all_stopped or each["id"] == stopped or each["id"] in self._stopped_threads)
            for each in listed
        )

    def _one_that_waits(self, threads: tuple[ThreadInfo, ...]) -> tuple[int | None, tuple[Frame, ...]]:
        """When nothing ran, delve names no goroutine: the first one that is in the project's code."""
        stacks = ((each.id, self._frames(each.id)) for each in threads[:_MOST_WAITING])
        return next((found for found in stacks if any(_is_own(frame) for frame in found[1])), (self._thread, ()))

    def _frames(self, thread: int | None) -> tuple[Frame, ...]:
        return () if thread is None else self.frames(thread).result(_TIMEOUT)

    def _frame(self, entry: dict, thread: int | None) -> Frame:
        path = (entry.get("source") or {}).get("path", "")
        return Frame(
            entry["id"], entry.get("name", ""), self._display(path), entry.get("line", 1) - 1, thread,
            entry.get("instructionPointerReference", ""),
        )

    def _display(self, path: str) -> str:
        if not path:
            return ""
        try:
            return pathlib.Path(path).relative_to(self._root).as_posix()
        except ValueError:
            return path

    def _finish(self) -> None:
        if self._ended.is_set():
            return
        self._flush_output()  # before the end: the owner drops what comes after it
        if self._starts_a_program:
            self._say_if_nowhere()
        if not self._begin_end():
            return
        if self._client is not None:
            try:
                self._client.request("disconnect", {}).result(_STOP_GRACE)
            except Exception:
                pass
            self._client.close()
        code = "" if self._exit_code is None else f" (code {self._exit_code})"
        self._publish("ended", self._ended_text(f"Debug ended{code}"), failed=self._exit_code not in (None, 0))
        self._work.shutdown(wait=False)

    def _ended_text(self, text: str) -> str:
        """What ended the session, and what helps when the system refused to trace the program."""
        return f"{text}: {_NO_TRACING_SAID}" if self._tracing_refused else text

    def _died(self) -> None:
        """The adapter is gone and the program was not over: say so, with its exit code and the
        last lines it wrote to stderr."""
        if self._ended.is_set():
            return
        code = None
        try:
            code = self._client.process.wait(_STOP_GRACE)
        except Exception:
            _LOGGER.debug("the adapter's exit code is unknown", exc_info=True)
        self._client.close()
        self._flush_output()
        tail = self._client.stderr_tail()
        self._deliver([f"debug adapter: {line}" for line in tail])  # the owner drops it once ended
        if not self._begin_end():
            return
        detail = ("" if code is None else f" (code {code})") + (f": {tail[-1]}" if tail else "")
        self._publish("ended", self._ended_text(f"Debugger stopped unexpectedly{detail}"), failed=True)
        self._work.shutdown(wait=False, cancel_futures=True)

    def _note(self, text: str) -> None:
        """A message in the status line, the state staying what it is."""
        with self._status_lock:
            if self._ended.is_set():
                return
            self._state = dataclasses.replace(self._state, text=text)
            self._on_state(self._state)  # under the lock: callbacks arrive in the order of the states

    def _fail(self, reason: str) -> None:
        if not self._begin_end():
            return
        if self._client is not None:
            self._client.close()
        self._publish("ended", self._ended_text(f"Debug failed: {reason}"), failed=True)
        self._work.shutdown(wait=False, cancel_futures=True)

    def _begin_end(self) -> bool:
        with self._status_lock:
            if self._ended.is_set():
                return False
            self._ended.set()
            return True

    def _publish(self, status: str, text: str, *more, **named) -> None:
        with self._status_lock:
            if self._ended.is_set() and status != "ended":
                return
            self._state = DebugState(status, text, *more, **named)
            self._on_state(self._state)


def _with_meaning(said: str) -> str:
    meaning = _SIGNALS.get(said.partition(" ")[0])
    return f"{said}, {meaning}" if meaning else said


def _move_arguments(thread: int, by_instruction: bool) -> dict:
    """What `next` and `stepIn` take: the thread, and the granularity when the step is by one instruction."""
    return {"threadId": thread, **({"granularity": "instruction"} if by_instruction else {})}


def _failed(error: Exception) -> Future:
    failed: Future = Future()
    failed.set_exception(error)
    return failed


def _launch_request(launch: dict) -> tuple[str, dict]:
    """The request ("launch" or "attach") and its arguments: `request` and `type` are the
    launch file's, not the protocol's."""
    arguments = {key: value for key, value in launch.items() if key not in ("request", "type")}
    request = launch.get("request", "launch")
    env = launch.get("env", {})
    if request == "launch" and isinstance(env, dict):  # a list is an adapter's own format: left alone
        arguments["env"] = with_colours(env)
    return request, arguments


def _one_line(text: str, limit: int) -> str:
    one_line = " ".join(str(text).split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1] + "…"


def _offered_filters(capabilities: dict) -> list[ExceptionFilter]:
    """The exception filters of the adapter's capabilities; an entry that is not one is skipped."""
    listed = capabilities.get("exceptionBreakpointFilters")
    entries = (
        [each for each in listed if isinstance(each, dict) and isinstance(each.get("filter"), str) and len(each["filter"]) <= MAX_ID]
        if isinstance(listed, list)
        else []
    )
    return [
        ExceptionFilter(each["filter"], _one_line(each.get("label") or each["filter"], _EXCEPTION_CHARS), each.get("default") is True)
        for each in entries[:_MAX_FILTERS]
        if not str(each.get("label")).startswith(_NOT_OFFERED)
    ]


def _breakpoints_request(
    source: str, items: list[tuple[int, Breakpoint]], capabilities: dict, temporary: list[int] = ()
) -> tuple[dict, list[str]]:
    """The `setBreakpoints` arguments of a file (a disabled breakpoint is left out; a field the
    adapter cannot take is left off; a `temporary` line is added unless a breakpoint is on it),
    and what it was asked for that the adapter cannot take."""
    unsupported = [
        feature
        for name, _key, capability, feature in _EXTRAS
        if not capabilities.get(capability) and any(getattr(each, name) for _line, each in items if each.enabled)
    ]
    breakpoints = [
        {
            "line": line + 1,
            **{
                key: getattr(each, name)
                for name, key, capability, _feature in _EXTRAS
                if getattr(each, name) and capabilities.get(capability)
            },
        }
        for line, each in items
        if each.enabled
    ]
    held = {entry["line"] - 1 for entry in breakpoints}
    breakpoints = sorted([*breakpoints, *({"line": line + 1} for line in temporary if line not in held)], key=lambda entry: entry["line"])
    return {"source": {"path": source}, "breakpoints": breakpoints}, unsupported


def _result(line: int, answer: dict) -> tuple[bool, int | None, str]:
    """(verified, the line the adapter put it on when not `line`, its message)."""
    moved_to = answer["line"] - 1 if "line" in answer else line
    return answer.get("verified", True), None if moved_to == line else moved_to, answer.get("message", "")


def _is_own(frame: Frame) -> bool:
    """In a file of the project."""
    return bool(frame.path) and not pathlib.PurePath(frame.path).is_absolute()


def _done(value: object) -> Future:
    done: Future = Future()
    done.set_result(value)
    return done


def _then(future: Future, following: Callable[[object], object]) -> Future:
    """What `following` makes of the answer: a value, or another future whose answer is waited for."""
    last: Future = Future()

    def pass_on(source: Future) -> None:
        try:
            value = source.result()
            following_it = following(value) if source is future else value
        except Exception as error:
            last.set_exception(error)
            return
        if isinstance(following_it, Future):
            following_it.add_done_callback(pass_on)
        else:
            last.set_result(following_it)

    future.add_done_callback(pass_on)
    return last


def _or_else(future: Future, again: Callable[[], Future]) -> Future:
    """What `again` gives when the adapter refuses the first."""
    either: Future = Future()

    def done(source: Future) -> None:
        if isinstance(source.exception(), DapError) and not isinstance(source.exception(), AdapterEnded):
            again().add_done_callback(lambda second: pass_on(second))
        else:
            pass_on(source)

    def pass_on(source: Future) -> None:
        if (error := source.exception()) is not None:
            either.set_exception(error)
        else:
            either.set_result(source.result())

    future.add_done_callback(done)
    return either


def mapped(future: Future, convert: Callable[[dict], object]) -> Future:
    mapped: Future = Future()

    def done(source: Future) -> None:
        try:
            mapped.set_result(convert(source.result()))
        except Exception as error:
            mapped.set_exception(error)

    future.add_done_callback(done)
    return mapped
