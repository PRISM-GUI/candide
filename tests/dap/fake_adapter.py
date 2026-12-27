"""A Debug Adapter Protocol adapter for tests: speaks DAP over stdio and records the requests
it gets, one JSON line each, in the file FAKE_DAP_LOG.

It stops once, on the first breakpoint it was given (line 1 without one), after
configurationDone. A step moves its line on by one and stops again; continue ends the program.

Environment: FAKE_DAP_CAPS (capabilities to advertise, comma separated), FAKE_DAP_MOVE ("3:5": the
adapter puts the breakpoint asked on line 3 on line 5), FAKE_DAP_UNVERIFIED (lines it cannot set),
FAKE_DAP_LATE_VERIFY (every breakpoint is unverified, then a `breakpoint` event verifies it),
FAKE_DAP_THREADS=2 (a second thread, "Worker"), FAKE_DAP_ONE_STOPPED (only the stopped thread
stops), FAKE_DAP_CONSOLE (a console output event at the start), FAKE_DAP_COUNTS (fails when
it is asked for more variables than there are, as gdb 14 to 17.1).

A value of the program is changed: FAKE_DAP_CAPS names supportsSetVariable or supportsSetExpression,
which the adapter then acts on; `x` of the Locals (reference 10) is the one value it changes, and any
other is refused with a message. Without either, an assignment is evaluated instead ("x = 10"), as
lldb does it, and answers the value as it is now.

Exceptions, restart, run to cursor: FAKE_DAP_FILTERS ("raised:Raised Exceptions:0,uncaught:Uncaught
Exceptions:1": id:label:default), FAKE_DAP_EXCEPTION (the first stop is an exception; `exceptionInfo`
says ValueError: boom, the stopped event's text something else), FAKE_DAP_EXCEPTION_TEXT (the
description), FAKE_DAP_EXIT_CODE (what the program exits with), FAKE_DAP_RUN_TO_BREAKS (a continue
stops at the next breakpoint line instead of ending the program). A `restart` stops again at the
breakpoint. FAKE_DAP_NO_EXITED (a continue sends `terminated` without `exited`),
FAKE_DAP_BAD_EXCEPTION_INFO (`exceptionInfo` answers with an id and a description that are no text),
FAKE_DAP_RUNS (the seconds after which the program ends, without a stop),
FAKE_DAP_HIT (the breakpoint each stop is said to be at; those on functions are 900, 901...).

A start that fails late: FAKE_DAP_LATE_REFUSAL (the launch is refused with this text, once configured),
FAKE_DAP_NOTHING_THERE (it is said to work, and no program follows). FAKE_DAP_EVENTS_AFTER: seconds
between the answer to the launch and the events of the program.

Stepping by instruction and disassembling: FAKE_DAP_POINTER (the address of the top frame's instruction, four
bytes further at each stop; without it the frames say nothing of it), FAKE_DAP_DISASSEMBLED (the file the
instructions are said to come from, the program by default), FAKE_DAP_START (where the function starts: the
instructions asked for before it are the padding of hint "invalid").

FAKE_DAP_SOURCE: the file of the frames ("none": they say none); FAKE_DAP_CALLED_BY_IT: the outer one stays in the program.
FAKE_DAP_ALL_WAIT: from the second stop on, the first thread has no stack, as delve's when no goroutine runs."""

import base64
import json
import os
import subprocess
import sys
import threading
import time

LONG = 40  # the reference of a value of 5000
_INSTRUCTION = 4  # bytes: of the machine this adapter stands for
_LINE = 12  # of the code, as a debugger says it: 1-based


def read():
    length = None
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        name, _, value = line.decode().partition(":")
        if name.lower() == "content-length":
            length = int(value)
    return json.loads(sys.stdin.buffer.read(length))


writing = threading.Lock()
frozen = threading.local()  # a held reply says what was true when it was asked


def write(message):
    data = json.dumps(message).encode()
    with writing:
        sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        sys.stdout.buffer.flush()


seq = 0


def send(kind, **fields):
    global seq
    seq += 1
    write({"seq": seq, "type": kind, **fields})


def event(name, body=None):
    send("event", event=name, body=body or {})


def respond(request, body=None, success=True, message=None):
    fields = {"request_seq": request["seq"], "command": request["command"], "success": success}
    if message:
        fields["message"] = message
    send("response", body=body or {}, **fields)


def log(request):
    path = os.environ.get("FAKE_DAP_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps({"command": request["command"], "arguments": request.get("arguments", {})}) + "\n")


class Adapter:
    program = ""
    line = 1
    stops = 0
    launch = None
    x_set = None  # what the user assigned to x in the console
    held = 0
    breakpoint_ids = 0
    breaks = None  # the lines asked of each file

    def __init__(self):
        self.breaks = {}

    def handle(self, request):
        if request["command"] in os.environ.get("FAKE_DAP_REFUSE", "").split(","):
            respond(request, success=False, message="refused")
            return
        if request["command"] in os.environ.get("FAKE_DAP_REFUSE_IN_BODY", "").split(","):
            respond(request, {"error": {"id": 1, "format": "personality set failed"}}, success=False)
            return
        handler = getattr(self, "on_" + request["command"], self.on_unknown)
        if self.holds(request["command"]):
            threading.Thread(
                target=self.answer_when_released, args=(handler, request, self.stops), daemon=True
            ).start()
        else:
            handler(request)

    def holds(self, command):
        """The first request of a command in FAKE_DAP_GATED waits for the file FAKE_DAP_GATE."""
        if command not in os.environ.get("FAKE_DAP_GATED", "").split(",") or self.held:
            return False
        self.held = 1
        return True

    def answer_when_released(self, handler, request, stops):
        frozen.stops = stops
        while not os.path.exists(os.environ["FAKE_DAP_GATE"]):
            time.sleep(0.01)
        handler(request)
        log({"command": "released", "arguments": {}})

    def x_value(self):
        return self.x_set or str(getattr(frozen, "stops", self.stops))

    def on_initialize(self, request):
        time.sleep(float(os.environ.get("FAKE_DAP_SLEEP", "0")))
        capabilities = {name: True for name in os.environ.get("FAKE_DAP_CAPS", "").split(",") if name}
        filters = [
            {"filter": id, "label": label, "default": default == "1"}
            for id, label, default in (each.split(":") for each in os.environ.get("FAKE_DAP_FILTERS", "").split(",") if each)
        ]
        extra = {"exceptionBreakpointFilters": filters} if filters else {}
        respond(request, {"supportsConfigurationDoneRequest": True, **capabilities, **extra})
        if os.environ.get("FAKE_DAP_DIE"):
            sys.stderr.write(os.environ.get("FAKE_DAP_STDERR", ""))
            sys.stderr.flush()
            sys.exit(3)

    def on_launch(self, request):
        arguments = request.get("arguments", {})
        if arguments.get("program") == "missing":
            respond(request, success=False, message="no such program")
            return
        self.program = arguments.get("program", "")
        self.launch = request
        if arguments.get("console") == "integratedTerminal":
            asked = {"kind": "integrated", "cwd": arguments["cwd"], "args": [os.environ.get("FAKE_DAP_TERMINAL", self.program), "two words"], "env": {"A": "1", "GONE": None}}
            send("request", command="runInTerminal", arguments=asked)
        self.start_debuggee()
        event("initialized")

    on_attach = on_launch

    def on_runInTerminal(self, response):
        log({"command": "runInTerminal answered", "arguments": {"success": response["success"]}})

    def start_debuggee(self):
        """A stand-in for the program: a process of the adapter's group, its pid recorded."""
        path = os.environ.get("FAKE_DAP_CHILD")
        if path:
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            with open(path, "a", encoding="utf-8") as file:
                file.write(f"{child.pid}\n")

    def on_setBreakpoints(self, request):
        asked = request["arguments"].get("breakpoints", [])
        moves = dict(pair.split(":") for pair in os.environ.get("FAKE_DAP_MOVE", "").split(",") if pair)
        refused = os.environ.get("FAKE_DAP_UNVERIFIED", "").split(",")
        late = bool(os.environ.get("FAKE_DAP_LATE_VERIFY"))
        results = []
        for entry in asked:
            self.breakpoint_ids += 1
            line = int(moves.get(str(entry["line"]), entry["line"]))
            ok = str(entry["line"]) not in refused and not late
            result = {"id": self.breakpoint_ids, "verified": ok, "line": line}
            if not ok:
                result["message"] = "pending" if late else "no code on this line"
            results.append(result)
        if results and self.stops == 0:
            self.line = results[0]["line"]
        self.breaks[request["arguments"]["source"]["path"]] = [each["line"] for each in results]
        respond(request, {"breakpoints": results})
        if late:
            for result in results:
                event("breakpoint", {"reason": "changed", "breakpoint": {"id": result["id"], "verified": True, "line": result["line"]}})

    def on_configurationDone(self, request):
        respond(request)
        if refusal := os.environ.get("FAKE_DAP_LATE_REFUSAL"):
            respond(self.launch, success=False, message=refusal)
            return
        respond(self.launch)
        if os.environ.get("FAKE_DAP_NOTHING_THERE"):
            return
        time.sleep(float(os.environ.get("FAKE_DAP_EVENTS_AFTER", "0")))
        if self.launch["command"] == "attach":
            event("process", {"name": self.program, "startMethod": "attach"})
        event("output", {"category": "stdout", "output": "hello\n"})
        if os.environ.get("FAKE_DAP_CONSOLE"):
            event("output", {"category": "console", "output": os.environ["FAKE_DAP_CONSOLE"] + "\n"})
        if runs := os.environ.get("FAKE_DAP_RUNS"):
            time.sleep(float(runs))
            event("exited", {"exitCode": 0})
            event("terminated")
            return
        self.stop("exception" if os.environ.get("FAKE_DAP_EXCEPTION") else "breakpoint")

    def on_setExceptionBreakpoints(self, request):
        respond(request)

    def on_setFunctionBreakpoints(self, request):
        respond(request, {"breakpoints": [{"id": 900 + at, "verified": True} for at, _each in enumerate(request["arguments"]["breakpoints"])]})

    def on_exceptionInfo(self, request):
        description = os.environ.get("FAKE_DAP_EXCEPTION_TEXT", "boom")
        if os.environ.get("FAKE_DAP_BAD_EXCEPTION_INFO"):
            respond(request, {"exceptionId": 7, "description": ["a"]})
            return
        respond(request, {"exceptionId": "ValueError", "description": description, "breakMode": "always"})

    def on_restart(self, request):
        respond(request)
        if not os.environ.get("FAKE_DAP_HOLD"):
            self.stop("breakpoint")

    def stop(self, reason):
        self.stops += 1
        one = bool(os.environ.get("FAKE_DAP_ONE_STOPPED"))
        thread = int(os.environ.get("FAKE_DAP_STEP_THREAD", "1")) if reason == "step" else 1
        extra = {"text": "ValueError (from the event)"} if reason == "exception" else {}
        if hit := os.environ.get("FAKE_DAP_HIT"):
            extra["hitBreakpointIds"] = [int(hit)]
        event("stopped", {"reason": reason, "threadId": thread, "allThreadsStopped": not one, **extra})

    def on_threads(self, request):
        threads = [{"id": 1, "name": "MainThread"}]
        if os.environ.get("FAKE_DAP_THREADS") == "2":
            threads.append({"id": 2, "name": "Worker"})
        respond(request, {"threads": threads})

    def on_stackTrace(self, request):
        if request["arguments"].get("threadId") == 1 and os.environ.get("FAKE_DAP_ALL_WAIT") and self.stops > 1:
            respond(request, {"stackFrames": []})
            return
        if request["arguments"].get("threadId") == 2:
            source = {"path": self.program}
            respond(request, {"stackFrames": [
                {"id": 2000, "name": "work", "line": 7, "column": 1, "source": source},
                {"id": 2001, "name": "run", "line": 30, "column": 1, "source": source},
            ]})
            return
        override = os.environ.get("FAKE_DAP_SOURCE")
        source = {"path": override or self.program}
        extra = {} if override == "none" else {"source": source}
        outer = {"source": {"path": self.program}} if os.environ.get("FAKE_DAP_CALLED_BY_IT") else extra
        if os.environ.get("FAKE_DAP_BAD_STACK"):
            respond(request, {"stackFrames": [{"name": "no id", "line": 1}]})
            return
        pointer = self.instruction_pointer()
        respond(request, {"stackFrames": [
            {"id": 1000, "name": "main", "line": self.line, "column": 1, **extra, **({"instructionPointerReference": pointer} if pointer else {})},
            {"id": 1001, "name": "<module>", "line": int(os.environ.get("FAKE_DAP_OUTER_LINE", "99")), "column": 1, **outer},
        ]})

    def instruction_pointer(self) -> str:
        """Where the top frame is in machine code: four bytes further at each stop."""
        base = os.environ.get("FAKE_DAP_POINTER")
        return "" if not base else hex(int(base, 16) + _INSTRUCTION * (self.stops - 1))

    def on_disassemble(self, request):
        """Four bytes an instruction, whose text is its address. The line of the code changes every other instruction
        and is said there alone; the file and the symbol once. Those asked for before the function's start, which
        FAKE_DAP_START tells, are the padding an adapter puts there."""
        asked = request["arguments"]
        first = int(asked["memoryReference"], 16) + _INSTRUCTION * int(asked.get("instructionOffset", 0))
        start = int(os.environ.get("FAKE_DAP_START", hex(first)), 16)
        path = os.environ.get("FAKE_DAP_DISASSEMBLED", self.program)
        instructions, path_said = [], False
        for number in range(int(asked.get("instructionCount", 0))):
            address = first + _INSTRUCTION * number
            entry = {"address": hex(address), "instruction": f"mov eax, {address:#x}"}
            if address < start:
                entry["presentationHint"] = "invalid"
            elif (address - start) % (2 * _INSTRUCTION) == 0:
                entry["line"] = _LINE + (address - start) // (2 * _INSTRUCTION)
                if not path_said:
                    entry["location"] = {"path": path}
                    entry["symbol"] = "main"
                    path_said = True
            instructions.append(entry)
        respond(request, {"instructions": instructions})

    def on_scopes(self, request):
        ref = 20 if request["arguments"].get("frameId") == 1001 else 10
        respond(request, {"scopes": [{"name": "Locals", "variablesReference": ref, "expensive": False}]})

    def on_variables(self, request):
        tables = {
            10: [
                {"name": "x", "value": "1", "type": "int", "variablesReference": 0},
                {"name": "point", "value": "Point", "type": "Point", "variablesReference": 11},
            ],
            11: [{"name": "y", "value": "2", "type": "int", "variablesReference": 0}],
            20: [{"name": "x", "value": "100", "type": "int", "variablesReference": 0}],
        }
        tables[10][0]["value"] = self.x_value()
        if os.environ.get("FAKE_DAP_COUNTS") and "count" in request["arguments"]:
            respond(request, success=False, message="list index out of range")
            return
        if request["arguments"]["variablesReference"] == LONG:  # as delve: 64 at first, the others by their numbers
            asked = request["arguments"]
            start, count = (asked["start"], asked["count"]) if asked.get("filter") == "indexed" else (0, 64)
            respond(request, {"variables": [{"name": f"[{n}]", "value": str(n), "variablesReference": 0} for n in range(start, min(start + count, 5000))]})
            return
        respond(request, {"variables": tables.get(request["arguments"]["variablesReference"], [])})

    def on_setVariable(self, request):
        """A value is changed where it is: `x` of the Locals is the one this adapter takes."""
        asked = request["arguments"]
        if (asked["variablesReference"], asked["name"]) != (10, "x"):
            respond(request, success=False, message=f"no variable {asked['name']} here")
            return
        self.x_set = str(asked["value"])
        respond(request, {"value": self.x_set, "type": "int", "variablesReference": 0})

    def on_setExpression(self, request):
        """A value is changed by what gives it: `x` alone here."""
        asked = request["arguments"]
        if asked["expression"] != "x":
            respond(request, success=False, message=f"{asked['expression']} cannot be changed")
            return
        self.x_set = str(asked["value"])
        respond(request, {"value": self.x_set, "type": "int", "variablesReference": 0})

    def on_readMemory(self, request):
        """Each byte is the low one of its address; nothing answers from 0xF0000000 on."""
        asked = request["arguments"]
        first = int(asked["memoryReference"], 16)
        data = b"" if first >= 0xF0000000 else bytes((first + place) & 0xFF for place in range(asked["count"]))
        respond(request, {"address": hex(first), "data": base64.b64encode(data).decode()})

    def on_evaluate(self, request):
        arguments = request["arguments"]
        expression = arguments["expression"]
        if expression.startswith("x = "):
            self.x_set = expression.removeprefix("x = ").strip()
            respond(request, {"result": self.x_set, "type": "int", "variablesReference": 0})
            return
        values = {
            "x": ("100" if arguments.get("frameId") == 1001 else self.x_value(), "int", 0),
            "x + 1": ("2", "int", 0),
            "point": ("Point", "Point", 11),
            "point.y": ("2", "int", 0),
            "many": ("[]int len: 5000", "[]int", LONG),
            "counter": (str(self.stops), "int", 0),
        }
        if expression not in values:
            respond(request, success=False, message=f"NameError: name '{expression}' is not defined")
            return
        result, kind, ref = values[expression]
        respond(request, {"result": result, "type": kind, "variablesReference": ref, **({"indexedVariables": 5000} if ref == LONG else {})})

    def on_continue(self, request):
        respond(request, {"allThreadsContinued": True})
        if os.environ.get("FAKE_DAP_STAY"):
            return
        ahead = sorted(line for lines in self.breaks.values() for line in lines if line > self.line)
        if os.environ.get("FAKE_DAP_RUN_TO_BREAKS") and ahead:
            self.line = ahead[0]
            self.stop("breakpoint")
            return
        if not os.environ.get("FAKE_DAP_NO_EXITED"):
            event("exited", {"exitCode": int(os.environ.get("FAKE_DAP_EXIT_CODE", "0"))})
        event("terminated")

    def step(self, request):
        respond(request)
        if os.environ.get("FAKE_DAP_HOLD"):
            return
        self.line += 1
        self.stop("step")

    on_next = on_stepIn = on_stepOut = step

    def on_pause(self, request):
        if os.environ.get("FAKE_DAP_DIE_ON_PAUSE"):
            sys.exit(4)
        respond(request)
        self.stop("pause")

    def on_disconnect(self, request):
        respond(request)
        sys.exit(0)

    def on_unknown(self, request):
        respond(request, success=False, message="unsupported")


adapter = Adapter()
while (request := read()) is not None:
    log(request)
    adapter.handle(request)
