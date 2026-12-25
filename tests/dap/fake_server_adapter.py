"""A debug adapter that is a server, as js-debug: it listens where its argument says, a connection starts the program, and it asks
for one more connection for each process, FAKE_JS_PROCESSES of them. Each stops at its first breakpoint, else at line 1; a step
goes one line further, continue ends it. What it was asked is in FAKE_DAP_LOG, a line of JSON each, "of" the process (0: the
program). FAKE_JS_BOGUS: it asks for another program to be debugged, too."""

import itertools
import json
import os
import socket
import sys
import threading

writing = threading.Lock()
left = int(os.environ.get("FAKE_JS_PROCESSES", "2"))
root = None


class Asked:
    """One connection."""

    def __init__(self, called):
        self.reading, self.writing = called.makefile("rb"), called.makefile("wb")
        self.numbers = itertools.count(1)
        self.process, self.line = 0, 1

    def send(self, kind, **fields):
        data = json.dumps({"seq": next(self.numbers), "type": kind, **fields}).encode()
        with writing:
            self.writing.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
            self.writing.flush()

    def event(self, name, **body):
        self.send("event", event=name, body=body)

    def serve(self):
        while line := self.reading.readline():
            self.reading.readline()
            self.take(json.loads(self.reading.read(int(line.partition(b":")[2]))))

    def take(self, message):
        name = message["command"]
        log(self.process, name, message.get("arguments") if message["type"] == "request" else message["success"])
        if message["type"] == "request":
            body = getattr(self, f"on_{name}", lambda _arguments: {})(message.get("arguments") or {})
            self.send("response", request_seq=message["seq"], command=name, success=True, body=body)
            getattr(self, f"after_{name}", lambda: None)()

    def on_initialize(self, _arguments):
        return {"supportsConfigurationDoneRequest": True, "supportsRestartRequest": True}

    def on_launch(self, arguments):
        global root
        self.process = int(arguments.get("__pendingTargetId", 0))
        root = root or self
        return {}

    def after_launch(self):
        self.event("initialized")

    def on_setBreakpoints(self, arguments):
        asked = [each["line"] for each in arguments["breakpoints"]]
        self.line = asked[0] if asked else self.line
        if self.process:
            return {"breakpoints": [{"id": 70 + n, "verified": True, "line": line} for n, line in enumerate(asked)]}
        return {"breakpoints": [{"id": 7 + n, "verified": False, "message": "breakpoint.provisionalBreakpoint"} for n, _line in enumerate(asked)]}

    def after_configurationDone(self):
        if self.process:
            self.stop("breakpoint")
            return
        for number in range(1, left + 1):
            self.ask(name=f"process {number}", __pendingTargetId=str(number))
        if "FAKE_JS_BOGUS" in os.environ:
            self.ask(name="another", program="/bin/other")

    def ask(self, **configuration):
        self.send("request", command="startDebugging", arguments={"request": "launch", "configuration": {"type": "pwa-node", **configuration}})

    def stop(self, reason):
        self.event("output", category="stdout", output="Debugger attached.\n")
        self.event("stopped", reason=reason, threadId=self.process, allThreadsStopped=False)

    def on_threads(self, _arguments):
        return {"threads": [{"id": self.process, "name": f"process {self.process}"}]}

    def on_stackTrace(self, _arguments):
        source = {"path": os.path.join(os.getcwd(), "a.js")}
        return {"stackFrames": [{"id": 3, "name": f"main of {self.process}", "line": self.line, "column": 1, "source": source}]}

    def on_scopes(self, _arguments):
        return {"scopes": [{"name": "Local: main", "variablesReference": 5, "expensive": False}]}

    def on_variables(self, _arguments):
        return {"variables": [{"name": "who", "value": str(self.process), "variablesReference": 0}]}

    def on_next(self, _arguments):
        self.line += 1

    def after_next(self):
        self.stop("step")

    def after_continue(self):
        global left
        self.event("output", category="stdout", output=f"{self.process} is done\n")
        self.event("terminated")
        left -= 1
        if not left:
            root.event("terminated")


def log(of, name, arguments):
    with writing, open(os.environ["FAKE_DAP_LOG"], "a", encoding="utf-8") as file:
        file.write(json.dumps({"of": of, "command": name, "arguments": arguments}) + "\n")


where = sys.argv[1]
if os.path.isabs(where):
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(where)
    listener.listen()
else:
    listener = socket.create_server(("127.0.0.1", int(where)))
    where = "127.0.0.1:%d" % listener.getsockname()[1]
print(f"Debug server listening at {where}", flush=True)
while True:
    called, _address = listener.accept()
    threading.Thread(target=Asked(called).serve, daemon=True).start()
