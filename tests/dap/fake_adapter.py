"""A Debug Adapter Protocol adapter for tests: speaks DAP over stdio and records the requests
it gets, one JSON line each, in the file FAKE_DAP_LOG.

It stops once, on the first breakpoint it was given (line 1 without one), after
configurationDone. A step moves its line on by one and stops again; continue ends the program."""

import json
import os
import subprocess
import sys
import threading
import time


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
        respond(request, {"supportsConfigurationDoneRequest": True})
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
        self.start_debuggee()
        event("initialized")

    def start_debuggee(self):
        """A stand-in for the program: a process of the adapter's group, its pid recorded."""
        path = os.environ.get("FAKE_DAP_CHILD")
        if path:
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            with open(path, "a", encoding="utf-8") as file:
                file.write(f"{child.pid}\n")

    def on_setBreakpoints(self, request):
        lines = [entry["line"] for entry in request["arguments"].get("breakpoints", [])]
        if lines:
            self.line = lines[0]
        respond(request, {"breakpoints": [{"verified": True, "line": line} for line in lines]})

    def on_configurationDone(self, request):
        respond(request)
        respond(self.launch)
        event("output", {"category": "stdout", "output": "hello\n"})
        self.stop("breakpoint")

    def stop(self, reason):
        self.stops += 1
        event("stopped", {"reason": reason, "threadId": 1, "allThreadsStopped": True})

    def on_threads(self, request):
        respond(request, {"threads": [{"id": 1, "name": "MainThread"}]})

    def on_stackTrace(self, request):
        override = os.environ.get("FAKE_DAP_SOURCE")
        source = {"path": override or self.program}
        extra = {} if override == "none" else {"source": source}
        if os.environ.get("FAKE_DAP_BAD_STACK"):
            respond(request, {"stackFrames": [{"name": "no id", "line": 1}]})
            return
        respond(request, {"stackFrames": [
            {"id": 1000, "name": "main", "line": self.line, "column": 1, **extra},
            {"id": 1001, "name": "<module>", "line": int(os.environ.get("FAKE_DAP_OUTER_LINE", "99")), "column": 1, **extra},
        ]})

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
        respond(request, {"variables": tables.get(request["arguments"]["variablesReference"], [])})

    def on_evaluate(self, request):
        arguments = request["arguments"]
        expression = arguments["expression"]
        if expression == "x = 10":
            self.x_set = "10"
            respond(request, {"result": "", "variablesReference": 0})
            return
        values = {
            "x": ("100" if arguments.get("frameId") == 1001 else self.x_value(), "int", 0),
            "x + 1": ("2", "int", 0),
            "point": ("Point", "Point", 11),
            "point.y": ("2", "int", 0),
            "counter": (str(self.stops), "int", 0),
        }
        if expression not in values:
            respond(request, success=False, message=f"NameError: name '{expression}' is not defined")
            return
        result, kind, ref = values[expression]
        respond(request, {"result": result, "type": kind, "variablesReference": ref})

    def on_continue(self, request):
        respond(request, {"allThreadsContinued": True})
        if os.environ.get("FAKE_DAP_STAY"):
            return
        event("exited", {"exitCode": 0})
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
