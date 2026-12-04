"""One debug session: the adapter's start-up, the breakpoints it is given, and what each stop
shows. Runs on its own thread; it reports through `on_state` and `on_output` from there."""

import dataclasses
import logging
import pathlib
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from candide.core.breakpoints import Breakpoint, Breakpoints
from candide.core.debugger import DebugState, EvalResult, Frame, Scope, ThreadInfo, Variable
from candide.dap.client import AdapterEnded, DapClient, DapError

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = 30.0  # a first launch loads a lot
_STOP_GRACE = 2.0
_FRAMES = 50
_MOVES = {"continue": "Continue", "next": "Step over", "stepIn": "Step into", "stepOut": "Step out"}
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
    ):
        self._argv, self._cwd, self._env = argv, cwd, env
        self._request, self._arguments = _launch_request(launch)
        self._breakpoints = breakpoints
        self._root = pathlib.Path(root)
        self._on_state = on_state
        self._on_output = on_output
        self._work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-debug")
        self._initialized = threading.Event()
        self._ended = threading.Event()
        self._client: DapClient | None = None
        self._thread: int | None = None
        self._exit_code: int | None = None
        self._state = DebugState()
        self._stops = 0
        self._program_ended = False  # the adapter said the program is over: its exit is no crash
        self._status_lock = threading.RLock()
        self._capabilities: dict = {}
        self._unsupported_said: set[str] = set()
        self._held_notes: list[str] = []  # said once the status stops saying "Starting"
        self._stopped_threads: set[int] = set()  # the threads known to be stopped, whichever stop said so
        self._sent: dict[str, dict] = {}  # the last request of each file, to send none twice
        self._asked: dict[int, tuple[str, int]] = {}  # an adapter's breakpoint id -> (file, line)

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
                self._client = DapClient(
                    self._argv, self._cwd, self._env, self._event, self._adapter_closed
                )
            except OSError as error:
                self._fail(str(error))
                return
        self._publish("starting", "Starting the debugger…")
        self._submit(self._starting)

    def set_breakpoints(self, path: str) -> None:
        """Tells the adapter `path`'s breakpoints as they are now."""
        self._submit(self._job, "Breakpoints", self._send_breakpoints, path)

    def resume(self, thread: int | None = None) -> bool:
        return self._move("continue", thread)

    def step_over(self, thread: int | None = None) -> bool:
        return self._move("next", thread)

    def step_into(self, thread: int | None = None) -> bool:
        return self._move("stepIn", thread)

    def step_out(self, thread: int | None = None) -> bool:
        return self._move("stepOut", thread)

    def pause(self) -> bool:
        if self._client is None or self._ended.is_set():
            return False
        self._submit(self._job, "Pause", self._pause)
        return True

    def stop(self) -> None:
        """Ends the program and the adapter. Idempotent; any thread but the session's own."""
        if not self._begin_end():
            return
        client = self._client
        if client is not None:
            try:
                client.request("disconnect", {"terminateDebuggee": True}).result(_STOP_GRACE)
            except Exception:
                _LOGGER.debug("disconnect did not complete", exc_info=True)
            client.close()
        self._publish("ended", "Debug stopped")
        self._work.shutdown(wait=False, cancel_futures=True)

    def _submit(self, job, *args) -> None:
        try:
            self._work.submit(job, *args)
        except RuntimeError:  # the session has ended and shut its worker down
            pass

    def scopes(self, frame_id: int) -> Future:
        return _mapped(
            self._ask("scopes", {"frameId": frame_id}),
            lambda body: [Scope(scope["name"], scope.get("variablesReference", 0)) for scope in body["scopes"]],
        )

    def variables(self, ref: int) -> Future:
        return _mapped(
            self._ask("variables", {"variablesReference": ref}),
            lambda body: [
                Variable(
                    variable["name"],
                    variable.get("value", ""),
                    variable.get("type", ""),
                    variable.get("variablesReference", 0),
                )
                for variable in body["variables"]
            ],
        )

    def frames(self, thread: int) -> Future:
        return _mapped(
            self._ask("stackTrace", {"threadId": thread, "startFrame": 0, "levels": _FRAMES}),
            lambda body: tuple(self._frame(entry, thread) for entry in body.get("stackFrames", [])),
        )

    def evaluate(self, expression: str, frame_id: int, context: str) -> Future:
        return _mapped(
            self._ask("evaluate", {"expression": expression, "frameId": frame_id, "context": context}),
            lambda body: EvalResult(
                body.get("result", ""), body.get("type", ""), body.get("variablesReference", 0)
            ),
        )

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
        self._capabilities = self._client.request("initialize", _CLIENT).result(_TIMEOUT)
        launched = self._client.request(self._request, self._arguments)
        launched.add_done_callback(lambda _future: self._initialized.set())  # a refusal ends the wait
        if not self._initialized.wait(_TIMEOUT):
            raise DapError("the debug adapter did not start")
        if launched.done():
            launched.result()
        for path in self._breakpoints.paths():
            self._send_breakpoints(path)
        self._client.request("configurationDone").result(_TIMEOUT)
        self._publish("running", "Running")
        for text in self._held_notes:
            self._note(text)
        self._held_notes.clear()

    def _send_breakpoints(self, path: str) -> None:
        arguments, unsupported = _breakpoints_request(
            str(self._root / path), self._breakpoints.items(path), self._capabilities
        )
        for feature in [each for each in unsupported if each not in self._unsupported_said]:
            self._unsupported_said.add(feature)
            self._announce(f"The debug adapter does not support {feature}: set as plain breakpoints")
        if arguments == self._sent.get(path):
            return
        try:
            body = self._client.request("setBreakpoints", arguments).result(_TIMEOUT)
        except AdapterEnded:
            raise
        except DapError as error:
            self._note(f"Breakpoints of {path} refused: {error}")
            return
        self._sent[path] = arguments
        self._verified(path, [entry["line"] - 1 for entry in arguments["breakpoints"]], body.get("breakpoints", []))

    def _announce(self, text: str) -> None:
        """In the output, where a later status cannot cover it, and in the status line (after
        "Running" when the session is still starting)."""
        self._on_output([f"debug adapter: {text}"])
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

    def _breakpoint_event(self, body: dict) -> None:
        answer = body.get("breakpoint") or {}
        where = self._asked.get(answer.get("id"))
        if where is None or body.get("reason") not in ("changed", "new"):
            return
        path, line = where
        verified, moved_to, message = _result(line, answer)
        self._breakpoints.apply_results(path, [(line, verified, moved_to, message)])
        self._asked[answer["id"]] = (path, line if moved_to is None else moved_to)

    def _move(self, command: str, thread: int | None) -> bool:
        with self._status_lock:
            if self._state.status != "paused" or self._thread is None:
                return False
            previous = self._state
            target = thread if self._may_target(thread) else self._thread
        if command == "continue":
            self._stopped_threads.clear()
        self._publish("running", "Running")
        sent = self._client.request(command, {"threadId": target})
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
        self._publish(
            previous.status, f"{_MOVES[command]} failed: {error}", previous.frames, previous.stop,
            previous.threads, previous.thread,
        )

    def _pause(self) -> None:
        thread = self._thread
        if thread is None:
            thread = self._client.request("threads").result(_TIMEOUT)["threads"][0]["id"]
        self._client.request("pause", {"threadId": thread}).result(_TIMEOUT)

    def _event(self, name: str, body: dict) -> None:
        if name == "initialized":
            self._initialized.set()
        elif name == "stopped":
            self._submit(self._job, "Stop", self._stopped, body)
        elif name == "continued":
            if body.get("allThreadsContinued", True):
                self._stopped_threads.clear()
            self._publish("running", "Running")
        elif name == "breakpoint":
            self._submit(self._job, "Breakpoint", self._breakpoint_event, body)
        elif name == "output" and body.get("category") in ("stdout", "stderr", "console"):
            # simplify: each event's text is split into lines; a line cut across events shows as two
            self._on_output(body.get("output", "").splitlines())
        elif name == "exited":
            self._program_ended = True
            self._exit_code = body.get("exitCode")
        elif name == "terminated":
            self._program_ended = True
            self._submit(self._finish)

    def _adapter_closed(self) -> None:
        if self._ended.is_set():
            return
        self._submit(self._finish if self._program_ended else self._died)

    def _stopped(self, body: dict) -> None:
        if self._ended.is_set():
            return
        self._thread = body.get("threadId", self._thread)
        reason = body.get("reason", "")
        threads = self._threads(self._thread, body.get("allThreadsStopped", True))
        self._stopped_threads = {each.id for each in threads if each.stopped}
        try:
            frames, trouble = self._frames(self._thread), ""
        except AdapterEnded:
            raise
        except Exception as error:  # the stop still shows, and can be stepped from
            _LOGGER.debug("the stack could not be read", exc_info=True)
            frames, trouble = (), f": the stack could not be read: {error or type(error).__name__}"
        where = f"{frames[0].path}:{frames[0].line + 1}" if frames and frames[0].path else ""
        text = f"Paused at {where} ({reason})" if where else f"Paused ({reason}){trouble}"
        self._stops += 1
        self._publish("paused", text, frames, self._stops, threads, self._thread)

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

    def _frames(self, thread: int | None) -> tuple[Frame, ...]:
        return () if thread is None else self.frames(thread).result(_TIMEOUT)

    def _frame(self, entry: dict, thread: int | None) -> Frame:
        path = (entry.get("source") or {}).get("path", "")
        return Frame(entry["id"], entry.get("name", ""), self._display(path), entry.get("line", 1) - 1, thread)

    def _display(self, path: str) -> str:
        if not path:
            return ""
        try:
            return pathlib.Path(path).relative_to(self._root).as_posix()
        except ValueError:
            return path

    def _finish(self) -> None:
        if not self._begin_end():
            return
        if self._client is not None:
            try:
                self._client.request("disconnect", {}).result(_STOP_GRACE)
            except Exception:
                pass
            self._client.close()
        code = "" if self._exit_code is None else f" (code {self._exit_code})"
        self._publish("ended", f"Debug ended{code}")
        self._work.shutdown(wait=False)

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
        tail = self._client.stderr_tail()
        self._on_output([f"debug adapter: {line}" for line in tail])  # the owner drops it once ended
        if not self._begin_end():
            return
        detail = ("" if code is None else f" (code {code})") + (f": {tail[-1]}" if tail else "")
        self._publish("ended", f"Debugger stopped unexpectedly{detail}")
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
        self._publish("ended", f"Debug failed: {reason}")
        self._work.shutdown(wait=False, cancel_futures=True)

    def _begin_end(self) -> bool:
        with self._status_lock:
            if self._ended.is_set():
                return False
            self._ended.set()
            return True

    def _publish(
        self,
        status: str,
        text: str,
        frames: tuple[Frame, ...] = (),
        stop: int = 0,
        threads: tuple[ThreadInfo, ...] = (),
        thread: int | None = None,
    ) -> None:
        with self._status_lock:
            if self._ended.is_set() and status != "ended":
                return
            self._state = DebugState(status, text, frames, stop, threads, thread)
            self._on_state(self._state)


def _launch_request(launch: dict) -> tuple[str, dict]:
    """The request ("launch" or "attach") and its arguments: `request` and `type` are the
    launch file's, not the protocol's."""
    arguments = {key: value for key, value in launch.items() if key not in ("request", "type")}
    return launch.get("request", "launch"), arguments


def _breakpoints_request(source: str, items: list[tuple[int, Breakpoint]], capabilities: dict) -> tuple[dict, list[str]]:
    """The `setBreakpoints` arguments of a file (a disabled breakpoint is left out; a field the
    adapter cannot take is left off), and what it was asked for that the adapter cannot take."""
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
    return {"source": {"path": source}, "breakpoints": breakpoints}, unsupported


def _result(line: int, answer: dict) -> tuple[bool, int | None, str]:
    """(verified, the line the adapter put it on when not `line`, its message)."""
    moved_to = answer["line"] - 1 if "line" in answer else line
    return answer.get("verified", True), None if moved_to == line else moved_to, answer.get("message", "")


def _mapped(future: Future, convert: Callable[[dict], object]) -> Future:
    mapped: Future = Future()

    def done(source: Future) -> None:
        try:
            mapped.set_result(convert(source.result()))
        except Exception as error:
            mapped.set_exception(error)

    future.add_done_callback(done)
    return mapped
