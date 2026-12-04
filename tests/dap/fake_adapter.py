"""A Debug Adapter Protocol adapter for tests: speaks DAP over stdio and records the requests
it gets, one JSON line each, in the file FAKE_DAP_LOG.

It stops once, on the first breakpoint it was given (line 1 without one), after
configurationDone. A step moves its line on by one and stops again; continue ends the program."""

import json
import os
import sys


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


def write(message):
    data = json.dumps(message).encode()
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
    launch = None

    def handle(self, request):
        getattr(self, "on_" + request["command"], self.on_unknown)(request)

    def on_initialize(self, request):
        respond(request, {"supportsConfigurationDoneRequest": True})
        if os.environ.get("FAKE_DAP_DIE"):
            sys.exit(3)

    def on_launch(self, request):
        arguments = request.get("arguments", {})
        if arguments.get("program") == "missing":
            respond(request, success=False, message="no such program")
            return
        self.program = arguments.get("program", "")
        self.launch = request
        event("initialized")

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
        event("stopped", {"reason": reason, "threadId": 1, "allThreadsStopped": True})

    def on_threads(self, request):
        respond(request, {"threads": [{"id": 1, "name": "MainThread"}]})

    def on_stackTrace(self, request):
        source = {"path": self.program}
        respond(request, {"stackFrames": [
            {"id": 1000, "name": "main", "line": self.line, "column": 1, "source": source},
            {"id": 1001, "name": "<module>", "line": 99, "column": 1, "source": source},
        ]})

    def on_scopes(self, request):
        respond(request, {"scopes": [{"name": "Locals", "variablesReference": 10, "expensive": False}]})

    def on_variables(self, request):
        tables = {
            10: [
                {"name": "x", "value": "1", "type": "int", "variablesReference": 0},
                {"name": "point", "value": "Point", "type": "Point", "variablesReference": 11},
            ],
            11: [{"name": "y", "value": "2", "type": "int", "variablesReference": 0}],
        }
        respond(request, {"variables": tables.get(request["arguments"]["variablesReference"], [])})

    def on_continue(self, request):
        respond(request, {"allThreadsContinued": True})
        event("exited", {"exitCode": 0})
        event("terminated")

    def step(self, request):
        respond(request)
        self.line += 1
        self.stop("step")

    on_next = on_stepIn = on_stepOut = step

    def on_pause(self, request):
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
