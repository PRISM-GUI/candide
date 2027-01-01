import asyncio
import concurrent.futures
import json
import logging
import os
import pathlib
import shutil
import sys
import threading
import time

import pytest
from conftest import process_alive as _alive
from lsprotocol import types
from pygls.uris import from_fs_path

from candide.core.code_model import (
    Coloured,
    Completion,
    Hint,
    Call,
    CodeAction,
    FileChange,
    CommandError,
    HierarchyItem,
    RenameError,
    ServerCommand,
    Signature,
    Symbol,
    TextEdit,
    Unavailable,
)
from candide.core.location import Location, Position, Range
from candide.lsp.session import LspSession, _coloured, _completions, _hint, _Places, _hover_text, _signature, _symbol_kind, _workspace_symbol

CONTENT = 'x: int = "a"\ndef f():\n    return 1\nf()\n'

FAKE_SERVER = """
import json
import sys

log = sys.argv[1]
stream = sys.stdin.buffer


def read_message():
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    if length is None:
        return None
    return json.loads(stream.read(length))


def send(message):
    body = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(
        b"Content-Length: " + str(len(body)).encode() + b"\\r\\n\\r\\n" + body
    )
    sys.stdout.buffer.flush()


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {}}})
    elif method == "textDocument/didOpen":
        with open(log, "a", encoding="utf-8") as opened:
            opened.write(message["params"]["textDocument"]["uri"] + "\\n")
        sys.exit(0)
"""

HANGING_SERVER = """
import os
import sys
import time

with open(sys.argv[1], "w", encoding="utf-8") as pid_file:
    pid_file.write(str(os.getpid()))
time.sleep(60)
"""

RECORDING_SERVER = """
import json
import sys

log = sys.argv[1]
stream = sys.stdin.buffer


def read_message():
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    if length is None:
        return None
    return json.loads(stream.read(length))


def send(message):
    body = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(
        b"Content-Length: " + str(len(body)).encode() + b"\\r\\n\\r\\n" + body
    )
    sys.stdout.buffer.flush()


def record(event, document):
    with open(log, "a", encoding="utf-8") as opened:
        opened.write(json.dumps({"event": event, "uri": document["uri"],
                                 "text": document.get("text"),
                                 "version": document.get("version")}) + "\\n")


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {}}})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": message["id"], "result": None})
    elif method == "exit":
        break
    elif method == "textDocument/didOpen":
        record("open", message["params"]["textDocument"])
    elif method == "textDocument/didClose":
        record("close", message["params"]["textDocument"])
    elif method == "textDocument/didChange":
        change = message["params"]["contentChanges"][0]
        record(
            "change",
            {
                "uri": message["params"]["textDocument"]["uri"],
                "text": change["text"],
                "version": message["params"]["textDocument"]["version"],
            },
        )
"""


def _langserver() -> list[str]:
    found = shutil.which("basedpyright-langserver")
    if found:
        return [found, "--stdio"]
    return [
        str(pathlib.Path(sys.executable).with_name("basedpyright-langserver")),
        "--stdio",
    ]


def _wait(predicate, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    return None


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text(CONTENT)
    return tmp_path


@pytest.fixture
def session(project):
    diagnostics = []
    statuses = []

    def on_diagnostics(path, version, items):
        diagnostics.append((path, version, items))

    def on_status(status):
        statuses.append(status)

    server = LspSession(_langserver(), project, {}, on_diagnostics, on_status)
    server.start()
    yield server, diagnostics, statuses
    server.stop()


@pytest.mark.timeout(60)
def test_diagnostics_arrive_for_a_type_error(session):
    server, diagnostics, _ = session

    server.open("a.py", "python", CONTENT, 0)

    def error():
        for path, version, items in diagnostics:
            if path == "a.py" and any(item.severity == "error" for item in items):
                return path, version, items
        return None

    reported = _wait(error)
    assert reported is not None, diagnostics
    path, version, items = reported
    assert version == 0
    errors = [item for item in items if item.severity == "error"]
    assert errors[0].range.start.line == 0


@pytest.mark.timeout(60)
def test_definition_of_a_call_points_at_the_def(session):
    server, _, _ = session
    server.open("a.py", "python", CONTENT, 0)
    call = Location("a.py", Range(Position(3, 0), Position(3, 0)))

    locations = _wait(lambda: server.definition(call))

    assert locations, "no definition"
    assert locations[0].path == "a.py"
    assert locations[0].range.start.line == 1


@pytest.mark.timeout(60)
def test_hover_names_the_function(session):
    server, _, _ = session
    server.open("a.py", "python", CONTENT, 0)
    call = Location("a.py", Range(Position(3, 0), Position(3, 0)))

    text = _wait(lambda: server.hover(call))

    assert text is not None
    assert "def f()" in text


@pytest.mark.timeout(60)
def test_completions_include_a_local_name(session):
    server, _, _ = session
    server.open("a.py", "python", CONTENT, 0)
    server.change("a.py", CONTENT + "f", 1)
    at = Location("a.py", Range(Position(4, 1), Position(4, 1)))

    labels = _wait(lambda: [item.label for item in server.completions(at)])

    assert "f" in labels


@pytest.mark.timeout(60)
def test_settings_reach_the_server_under_their_section(project):
    diagnostics = []
    settings = {
        "basedpyright": {"analysis": {"typeCheckingMode": "off"}},
        "python": {"analysis": {"typeCheckingMode": "off"}},
    }
    server = LspSession(
        _langserver(),
        project,
        settings,
        lambda path, version, items: diagnostics.append((path, version, items)),
        lambda status: None,
    )
    try:
        server.start()
        server.open("a.py", "python", CONTENT, 0)

        published = _wait(
            lambda: next((entry for entry in diagnostics if entry[0] == "a.py"), None)
        )

        assert published is not None, diagnostics
        time.sleep(0.5)
        assert not any(
            item.severity == "error" for _, _, items in diagnostics for item in items
        ), diagnostics
    finally:
        server.stop()


@pytest.mark.timeout(60)
def test_a_restart_reports_each_outage_and_replays_the_open_document(project):
    script = project / "fake_server.py"
    script.write_text(FAKE_SERVER)
    log = project / "opened.log"
    statuses = []
    server = LspSession(
        [sys.executable, str(script), str(log)],
        project,
        {},
        lambda *args: None,
        statuses.append,
    )
    try:
        server.start()
        server.open("a.py", "python", CONTENT, 0)
        assert _wait(lambda: len(statuses) == 1), statuses
        assert _wait(lambda: log.exists() and len(log.read_text().splitlines()) == 1)

        (project / "b.py").write_text("b = 2\n")
        server.open("b.py", "python", "b = 2\n", 0)

        assert _wait(lambda: len(statuses) == 2), statuses
        assert _wait(lambda: len(log.read_text().splitlines()) == 2), log.read_text()
        lines = log.read_text().splitlines()
        assert lines[1].endswith("/a.py")
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_stop_during_a_connect_kills_the_server(project):
    script = project / "hanging_server.py"
    script.write_text(HANGING_SERVER)
    pid_file = project / "server.pid"
    server = LspSession(
        [sys.executable, str(script), str(pid_file)],
        project,
        {},
        lambda *args: None,
        lambda status: None,
    )
    worker = threading.Thread(target=server.start, daemon=True)
    worker.start()
    try:
        assert _wait(lambda: pid_file.exists()), "server never started"
        pid = int(pid_file.read_text())

        server.stop()

        assert _wait(lambda: not worker.is_alive()), "start() still blocked"
        assert _wait(lambda: not _alive(pid)), "server process survived"
    finally:
        server.stop()


# Starts a child that holds the pipes open and never reads them, as basedpyright starts node.
WRAPPER_SERVER = """
import os
import subprocess
import sys

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1] + ".part", "w") as out:
    out.write(str(child.pid))
os.replace(sys.argv[1] + ".part", sys.argv[1])
child.wait()
"""


@pytest.mark.timeout(60)
@pytest.mark.skipif(os.name == "nt", reason="Windows ends the server's main process only")
def test_stop_during_a_connect_kills_the_servers_children_too(project):
    script = project / "wrapper_server.py"
    script.write_text(WRAPPER_SERVER)
    pid_file = project / "child.pid"
    server = LspSession(
        [sys.executable, str(script), str(pid_file)], project, {}, lambda *args: None, lambda status: None
    )
    threading.Thread(target=server.start, daemon=True).start()
    assert _wait(lambda: pid_file.exists()), "server never started"
    child = int(pid_file.read_text())
    try:
        server.stop()
        assert _wait(lambda: not _alive(child), 2), "the server's child survived"
    finally:
        if _alive(child):
            _kill({child})


@pytest.mark.timeout(60)
def test_a_missing_server_reports_once_and_answers_empty(project):
    statuses = []
    server = LspSession(
        ["no-such-server"], project, {}, lambda *args: None, statuses.append
    )
    try:
        server.start()
        server.open("a.py", "python", CONTENT, 0)
        at = Location("a.py", Range(Position(3, 0), Position(3, 0)))

        assert server.definition(at) == []
        assert server.hover(at) is None
        assert server.completions(at) == []

        server.open("a.py", "python", CONTENT, 0)
        assert server.definition(at) == []
        assert _wait(lambda: len(statuses) == 1), statuses
        assert statuses[0].startswith("python language server unavailable:")
    finally:
        server.stop()


def test_hover_marked_string_returns_its_code():
    hover = types.Hover(
        contents=[types.MarkedStringWithLanguage(value="def f()", language="python")]
    )

    assert _hover_text(hover) == "def f()"


def test_a_single_marked_string_returns_its_code():
    hover = types.Hover(
        contents=types.MarkedStringWithLanguage(value="def f()", language="python")
    )

    assert _hover_text(hover) == "def f()"


def _events(log):
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().split("\n")[:-1]]


def _recording_session(project):
    script = project / "recording_server.py"
    script.write_text(RECORDING_SERVER)
    log = project / "events.log"
    server = LspSession(
        [sys.executable, str(script), str(log)],
        project,
        {},
        lambda *args: None,
        lambda status: None,
    )
    server.start()
    return server, log


@pytest.mark.timeout(30)
def test_a_close_during_a_replay_is_not_undone(project):
    server, log = _recording_session(project)
    try:
        server.open("a.py", "python", "x = 1\n", 0)
        assert _wait(lambda: len(_events(log)) == 1), _events(log)

        server.close("a.py")
        assert _wait(lambda: len(_events(log)) == 2), _events(log)

        server._send_open(server._client, "a.py", "python", "x = 1\n", 0)
        time.sleep(0.3)
        assert [event["event"] for event in _events(log)] == ["open", "close"]

        server.open("a.py", "python", "x = 2\n", 1)
        assert _wait(lambda: len(_events(log)) == 3), _events(log)
        assert _events(log)[-1] == {
            "event": "open",
            "uri": from_fs_path(str(project / "a.py")),
            "text": "x = 2\n",
            "version": 1,
        }
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_reopening_a_file_sends_its_new_text(project):
    server, log = _recording_session(project)
    try:
        server.open("a.py", "python", "x = 1\n", 0)
        assert _wait(lambda: len(_events(log)) == 1), _events(log)

        server.open("a.py", "python", "x = 2\n", 1)

        assert _wait(lambda: len(_events(log)) == 3), _events(log)
        events = _events(log)
        assert [event["event"] for event in events] == ["open", "close", "open"]
        assert events[-1]["text"] == "x = 2\n"
        assert events[-1]["version"] == 1
    finally:
        server.stop()


@pytest.mark.timeout(60)
def test_a_change_publishes_diagnostics_for_the_new_version(session):
    server, diagnostics, _ = session
    server.open("a.py", "python", 'x: int = "a"\n', 0)
    assert _wait(lambda: [item for item in diagnostics if item[1] == 0])

    server.change("a.py", 'x: int = 1\ny: int = "b"\n', 1)

    published = _wait(lambda: [item for item in diagnostics if item[1] == 1])
    errors = [
        diagnostic
        for _, _, items in published
        for diagnostic in items
        if diagnostic.severity == "error"
    ]
    assert errors
    assert errors[0].range.start.line == 1


@pytest.mark.timeout(30)
def test_a_reopen_of_the_original_text_after_a_change_is_sent(project):
    server, log = _recording_session(project)
    try:
        server.open("a.py", "python", "x = 1\n", 0)
        assert _wait(lambda: len(_events(log)) == 1), _events(log)

        server.change("a.py", "x = 2\n", 1)
        assert _wait(lambda: len(_events(log)) == 2), _events(log)

        server.open("a.py", "python", "x = 1\n", 0)

        assert _wait(lambda: len(_events(log)) == 4), _events(log)
        events = _events(log)
        assert [event["event"] for event in events[-2:]] == ["close", "open"]
        assert events[-1]["text"] == "x = 1\n"
    finally:
        server.stop()


@pytest.mark.timeout(60)
def test_a_server_that_follows_edits_is_told_only_what_changed(project):
    script, log = project / "fake_server.py", project / "opened.log"
    script.write_text(RECORDING_SERVER.replace('"result": {"capabilities": {}}', '"result": {"capabilities": {"textDocumentSync": 2}}'))
    server = LspSession([sys.executable, str(script), str(log)], project, {}, lambda *args: None, lambda status: None)
    try:
        server.start()
        server.open("a.py", "python", "x = 1\ny = 2\n", 0)
        assert _wait(lambda: log.exists() and len(_events(log)) == 1)
        for version in range(1, 40):
            server.change("a.py", f"x = 1\ny = {'2' * (version + 1)}\n", version)
        assert _wait(lambda: len(_events(log)) == 40), _events(log)
        assert [(event["text"], event["version"]) for event in _events(log)[1:]] == [("2", version) for version in range(1, 40)]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_opening_does_not_wait_for_a_hanging_server(project):
    script = project / "hanging_open.py"
    script.write_text(HANGING_SERVER)
    pid_file = project / "hanging.pid"
    server = LspSession(
        [sys.executable, str(script), str(pid_file)],
        project,
        {},
        lambda *args: None,
        lambda status: None,
    )
    try:
        started = time.monotonic()
        server.start()
        server.open("a.py", "python", CONTENT, 0)
        elapsed = time.monotonic() - started

        assert elapsed < 2, elapsed
        assert _wait(lambda: pid_file.exists()), "server never started"
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_notifications_are_queued_in_order_without_waiting(project):
    server, log = _recording_session(project)
    try:
        assert _wait(lambda: server._client is not None)

        server.open("a.py", "python", "x = 1\n", 0)
        server.change("a.py", "x = 2\n", 1)
        server.close("a.py")

        assert _wait(lambda: len(_events(log)) == 3), _events(log)
        assert [event["event"] for event in _events(log)] == [
            "open",
            "change",
            "close",
        ]
        assert _events(log)[1]["text"] == "x = 2\n"
    finally:
        server.stop()


@pytest.mark.timeout(60)
def test_async_requests_return_answers(session):
    server, _, _ = session
    server.open("a.py", "python", CONTENT, 0)
    call = Location("a.py", Range(Position(3, 0), Position(3, 0)))

    assert _wait(lambda: server.definition_async(call).result(20))
    assert _wait(lambda: server.hover_async(call).result(20))
    labels = _wait(
        lambda: [item.label for item in server.completions_async(call).result(20)]
    )
    assert "f" in labels


@pytest.mark.timeout(30)
def test_the_status_names_the_sessions_language(project):
    statuses = []
    server = LspSession(
        ["no-such-server"],
        project,
        {},
        lambda *args: None,
        statuses.append,
        language="ruby",
    )
    try:
        server.start()
        assert _wait(lambda: statuses), statuses
        assert statuses[0].startswith("ruby language server unavailable:")
        began = time.monotonic()
        assert not server.wait_connected(30) and time.monotonic() - began < 5 and server.refusal == statuses[0]
    finally:
        server.stop()


SLOW_SERVER = """
import json
import sys

stream = sys.stdin.buffer


def read_message():
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    if length is None:
        return None
    return json.loads(stream.read(length))


def send(message):
    body = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(
        b"Content-Length: " + str(len(body)).encode() + b"\\r\\n\\r\\n" + body
    )
    sys.stdout.buffer.flush()


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {}}})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": message["id"], "result": None})
    elif method == "exit":
        break
"""


FIXED_SERVER = """
import json
import sys

from pygls.uris import from_fs_path

project = sys.argv[1]
switch_error = "--switch-error" in sys.argv
formats = "--formatting" in sys.argv
selection_ranges = "--selection-ranges" in sys.argv
imports = next((arg.partition("=")[2] for arg in sys.argv if arg.startswith("--imports=")), "")
quick_fixes = "--quick-fixes" in sys.argv
commands = "--commands" in sys.argv
renames_files = "--renames-files" in sys.argv
asked_renames = 0
hierarchy = "--hierarchy" in sys.argv
hierarchy_error = "--hierarchy-error" in sys.argv
hierarchy_hang = "--hierarchy-hang" in sys.argv
stream = sys.stdin.buffer


def uri(path):
    return from_fs_path(path)


def location(path, line, character):
    return {
        "uri": uri(project + "/" + path),
        "range": {
            "start": {"line": line, "character": character},
            "end": {"line": line, "character": character + 1},
        },
    }


def read_message():
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    if length is None:
        return None
    return json.loads(stream.read(length))


def send(message):
    body = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(
        b"Content-Length: " + str(len(body)).encode() + b"\\r\\n\\r\\n" + body
    )
    sys.stdout.buffer.flush()


def item(name, kind, path, line):
    return {
        "name": name,
        "kind": kind,
        "detail": "detail of " + name,
        "uri": uri(project + "/" + path),
        "range": location(path, line, 0)["range"],
        "selectionRange": location(path, line, 4)["range"],
    }


def span(line, character):
    return location("x", line, character)["range"]


def hierarchy_reply(message):
    method = message["method"]
    if hierarchy_hang:
        return
    if hierarchy_error and not method.startswith("textDocument/prepare"):
        send({"jsonrpc": "2.0", "id": message["id"],
              "error": {"code": -32803, "message": "boom"}})
        return
    if method.startswith("textDocument/prepare"):
        empty = message["params"]["position"]["line"] == 9
        result = None if empty else [item("centre", 12, "a.c", 2)]
    elif method == "callHierarchy/incomingCalls":
        result = [{"from": item("caller", 12, "b.c", 5), "fromRanges": [span(6, 1)]}]
    elif method == "callHierarchy/outgoingCalls":
        result = [{"to": item("callee", 6, "a.c", 8), "fromRanges": [span(3, 2), span(4, 2)]}]
    elif method == "typeHierarchy/supertypes":
        result = [item("Base", 5, "b.c", 1)]
    else:
        result = [item("Derived", 5, "c.c", 1), item("Other", 5, "d.c", 2)]
    send({"jsonrpc": "2.0", "id": message["id"], "result": result})


HIERARCHY_METHODS = {
    "textDocument/prepareCallHierarchy",
    "textDocument/prepareTypeHierarchy",
    "callHierarchy/incomingCalls",
    "callHierarchy/outgoingCalls",
    "typeHierarchy/supertypes",
    "typeHierarchy/subtypes",
}


while True:
    message = read_message()
    if message is None:
        break
    method = message.get("method")
    if method == "initialize":
        capabilities = {"documentFormattingProvider": True, "documentRangeFormattingProvider": True} if formats else {}
        capabilities |= {"referencesProvider": True, "declarationProvider": True, "workspaceSymbolProvider": True}
        if quick_fixes:
            capabilities["codeActionProvider"] = {"provided": True, "resolveProvider": True}
        if imports:
            capabilities["codeActionProvider"] = True
            capabilities["executeCommandProvider"] = {"commands": ["sort.imports"]}
        if selection_ranges:
            capabilities["selectionRangeProvider"] = True
        if renames_files:
            capabilities["workspace"] = {"fileOperations": {"willRename": {"filters": [{"pattern": {"glob": "**/*"}}]}}}
        if commands:
            capabilities["executeCommandProvider"] = {"commands": ["run.tool"]}
        if hierarchy:
            capabilities["callHierarchyProvider"] = True
            capabilities["typeHierarchyProvider"] = True
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": capabilities}})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": message["id"], "result": None})
    elif method == "exit":
        break
    elif method == "textDocument/didOpen":
        if quick_fixes:
            send({
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {
                    "uri": message["params"]["textDocument"]["uri"],
                    "diagnostics": [
                        {
                            "range": {
                                "start": {"line": 0, "character": 0},
                                "end": {"line": 0, "character": 2},
                            },
                            "severity": 1,
                            "code": "E1",
                            "source": "fake",
                            "message": "line zero problem",
                            "data": {"kind": "missing-include"},
                        },
                        {
                            "range": {
                                "start": {"line": 2, "character": 0},
                                "end": {"line": 2, "character": 1},
                            },
                            "severity": 2,
                            "code": "W1",
                            "source": "fake",
                            "message": "line two problem",
                            "data": {"kind": "unused"},
                        },
                    ],
                },
            })
    elif method == "textDocument/declaration":
        send({"jsonrpc": "2.0", "id": message["id"], "result": location("a.c", 1, 4)})
    elif method == "textDocument/references":
        send({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": [location("a.c", 1, 4), location("b.c", 0, 0)],
        })
    elif method == "textDocument/switchSourceHeader":
        if switch_error:
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32601, "message": "method not found"},
            })
        else:
            send({"jsonrpc": "2.0", "id": message["id"], "result": uri(project + "/a.h")})
    elif method == "textDocument/rename":
        new_name = message["params"]["newName"]
        if new_name == "b":
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "changes": {
                        uri(project + "/a.c"): [{
                            "range": {
                                "start": {"line": 0, "character": 4},
                                "end": {"line": 0, "character": 5},
                            },
                            "newText": new_name,
                        }],
                        uri(project + "/b.c"): [{
                            "range": {
                                "start": {"line": 0, "character": 0},
                                "end": {"line": 0, "character": 1},
                            },
                            "newText": new_name,
                        }],
                    },
                },
            })
        elif new_name == "c":
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "documentChanges": [
                        {
                            "textDocument": {"uri": uri(project + "/a.c"), "version": 0},
                            "edits": [{
                                "range": {
                                    "start": {"line": 1, "character": 0},
                                    "end": {"line": 1, "character": 2},
                                },
                                "newText": new_name,
                            }],
                        },
                        {"kind": "create", "uri": uri(project + "/c.c")},
                    ],
                },
            })
        else:
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32602, "message": "cannot rename this symbol"},
            })
    elif method == "workspace/willRenameFiles":
        asked_renames += 1
        change = {"textDocument": {"uri": uri(project + "/b.c"), "version": None}, "edits": [{"range": span(0, 1), "newText": "new"}]}
        change["edits"][0]["range"]["end"] = change["edits"][0]["range"]["start"]
        answer = {"documentChanges": [change] if asked_renames > 1 else []}  # the first time it still reads
        with open(project + "/renames.log", "a", encoding="utf-8") as opened:
            opened.write(json.dumps(message["params"]) + "\\n")
        send({"jsonrpc": "2.0", "id": message["id"], "result": answer})
    elif method in ("textDocument/formatting", "textDocument/rangeFormatting"):
        with open(project + "/formatting.log", "a", encoding="utf-8") as opened:
            opened.write(json.dumps(message["params"]) + "\\n")
        if message["params"]["textDocument"]["uri"].endswith("/b.c"):
            send({"jsonrpc": "2.0", "id": message["id"], "result": None})
        else:
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": [{
                    "range": {
                        "start": {"line": 0, "character": 0},
                        "end": {"line": 0, "character": 3},
                    },
                    "newText": "fmt",
                }],
            })
    elif method == "textDocument/selectionRange":
        def around(first, last):
            return {"start": {"line": 0, "character": first}, "end": {"line": 0, "character": last}}
        send({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": [
                {"range": around(at["character"], at["character"] + 1), "parent": {"range": around(0, 6)}}
                for at in message["params"]["positions"]
            ],
        })
    elif method == "textDocument/codeAction" and imports:
        with open(project + "/codeactions.log", "a", encoding="utf-8") as opened:
            opened.write(json.dumps(message["params"]) + "\\n")
        action = {"title": "Organize Imports", "kind": "source.organizeImports"}
        if imports == "command":
            action["command"] = {"title": "", "command": "sort.imports"}
        else:
            action["edit"] = {"changes": {uri(project + "/a.c"): [{"range": span(0, 0), "newText": "sorted"}]}}
        other = {"title": "Not asked for", "kind": "quickfix", "edit": {"changes": {}}}
        send({"jsonrpc": "2.0", "id": message["id"], "result": [other] if imports == "none" else [other, action]})
    elif method == "textDocument/codeAction":
        with open(project + "/codeactions.log", "a", encoding="utf-8") as opened:
            opened.write(json.dumps(message["params"]) + "\\n")
        send({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": [
                {
                    "title": "Add include",
                    "kind": "quickfix",
                    "edit": {
                        "changes": {
                            uri(project + "/a.c"): [
                                {
                                    "range": {
                                        "start": {"line": 0, "character": 0},
                                        "end": {"line": 0, "character": 0},
                                    },
                                    "newText": "#include <stdio.h>\\n",
                                },
                            ],
                        },
                    },
                },
                {"title": "Run tool", "command": "run.tool"},
                {"title": "Not ours", "command": "another.editors"},
                {
                    "title": "Move to a file",
                    "kind": "refactor.move",
                    "command": {"title": "", "command": "another.editors"},
                    "edit": {"documentChanges": [
                        {"kind": "create", "uri": uri(project + "/new.c"), "options": {"ignoreIfExists": True}},
                        {
                            "textDocument": {"uri": uri(project + "/new.c"), "version": None},
                            "edits": [{"range": span(0, 0), "newText": "moved"}],
                        },
                        {"kind": "rename", "oldUri": uri(project + "/b.c"), "newUri": uri(project + "/c.c")},
                        {"kind": "delete", "uri": uri(project + "/d.c")},
                    ]},
                },
                {"title": "Remove import", "kind": "refactor.rewrite"},
                {
                    "title": "Broken fix",
                    "kind": "quickfix",
                    "disabled": {"reason": "not available here"},
                    "edit": {"changes": {}},
                },
                {
                    "title": "Best fix",
                    "kind": "quickfix",
                    "isPreferred": True,
                    "edit": {
                        "changes": {
                            uri(project + "/a.c"): [
                                {
                                    "range": {
                                        "start": {"line": 1, "character": 0},
                                        "end": {"line": 1, "character": 0},
                                    },
                                    "newText": "fixed\\n",
                                },
                            ],
                        },
                    },
                },
            ],
        })
    elif method == "workspace/executeCommand":
        if message["params"].get("arguments"):
            send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32803, "message": "no such place"}})
            continue
        for number, change in enumerate([
            {"changes": {uri(project + "/a.c"): [{"range": span(0, 0), "newText": "ran"}]}},
            {"documentChanges": [{"kind": "create", "uri": uri(project + "/new.c")}]},
        ]):
            send({"jsonrpc": "2.0", "id": 900 + number, "method": "workspace/applyEdit", "params": {"edit": change}})
            with open(project + "/applied.log", "a", encoding="utf-8") as opened:
                opened.write(json.dumps(read_message()["result"]) + "\\n")
        send({"jsonrpc": "2.0", "id": message["id"], "result": None})
    elif method == "codeAction/resolve":
        with open(project + "/resolve.log", "a", encoding="utf-8") as opened:
            opened.write(json.dumps(message["params"]) + "\\n")
        send({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": {
                "title": message["params"]["title"],
                "kind": message["params"].get("kind"),
                "edit": {
                    "changes": {
                        uri(project + "/a.c"): [
                            {
                                "range": {
                                    "start": {"line": 2, "character": 0},
                                    "end": {"line": 2, "character": 9},
                                },
                                "newText": "",
                            },
                        ],
                    },
                },
            },
        })
    elif method == "textDocument/documentSymbol":
        if message["params"]["textDocument"]["uri"].endswith("/a.py"):
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": [{
                    "name": "A",
                    "detail": "",
                    "kind": 5,
                    "range": {
                        "start": {"line": 0, "character": 0},
                        "end": {"line": 2, "character": 0},
                    },
                    "selectionRange": {
                        "start": {"line": 0, "character": 6},
                        "end": {"line": 0, "character": 7},
                    },
                    "children": [{
                        "name": "run",
                        "detail": "",
                        "kind": 6,
                        "range": {
                            "start": {"line": 1, "character": 4},
                            "end": {"line": 2, "character": 0},
                        },
                        "selectionRange": {
                            "start": {"line": 1, "character": 13},
                            "end": {"line": 1, "character": 16},
                        },
                    }],
                }],
            })
        else:
            send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": [{
                    "name": "g",
                    "kind": 12,
                    "location": location("c.py", 4, 4),
                    "containerName": "f",
                }],
            })
    elif method == "workspace/symbol":
        send({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": [
                {
                    "name": "h",
                    "kind": 12,
                    "location": location("d.py", 2, 0),
                    "containerName": "m",
                },
                {
                    "name": "W",
                    "kind": 5,
                    "location": location("e.py", 0, 0),
                },
            ],
        })
    elif method in HIERARCHY_METHODS:
        hierarchy_reply(message)
"""


def _fixed_session(
    project,
    switch_error: bool = False,
    formatting: bool = False,
    quick_fixes: bool = False,
    commands: bool = False,
    renames_files: bool = False,
    hierarchy: bool = False,
    hierarchy_error: bool = False,
    hierarchy_hang: bool = False,
    selection_ranges: bool = False,
    imports: str = "",
):
    script = project / "fixed_server.py"
    script.write_text(FIXED_SERVER)
    args = [sys.executable, str(script), str(project)]
    if switch_error:
        args.append("--switch-error")
    if formatting:
        args.append("--formatting")
    if selection_ranges:
        args.append("--selection-ranges")
    if imports:
        args.append(f"--imports={imports}")
    if commands:
        args.append("--commands")
    if renames_files:
        args.append("--renames-files")
    if quick_fixes:
        args.append("--quick-fixes")
    if hierarchy:
        args.append("--hierarchy")
    if hierarchy_error:
        args.append("--hierarchy-error")
    if hierarchy_hang:
        args.append("--hierarchy-hang")
    server = LspSession(
        args,
        project,
        {},
        lambda *args2: None,
        lambda status: None,
    )
    server.start()
    return server


def _child_pids() -> set[int]:
    try:
        import psutil
    except ImportError:
        path = pathlib.Path(f"/proc/{os.getpid()}/task/{os.getpid()}/children")
        if not path.exists():
            return set()
        return {int(pid) for pid in path.read_text().split()}
    return {child.pid for child in psutil.Process().children(recursive=True)}


def _kill(pids: set[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass


@pytest.mark.timeout(120)
def test_stop_right_after_open_leaves_no_server_process(project):
    baseline = _child_pids()
    try:
        for _ in range(30):
            server = LspSession(
                _langserver(),
                project,
                {},
                lambda *args: None,
                lambda status: None,
            )
            server.start()
            server.open("a.py", "python", CONTENT, 0)
            server.stop()

        _wait(lambda: _child_pids() - baseline == set(), 5)
        leaked = _child_pids() - baseline
        assert not leaked, f"server processes left: {sorted(leaked)}"
    finally:
        _kill(_child_pids() - baseline)


@pytest.mark.timeout(30)
def test_a_failed_result_conversion_resolves_the_future(session):
    server, _, _ = session
    assert _wait(lambda: server._client is not None)
    loc = Location("a.py", Range(Position(1, 0), Position(1, 0)))

    future = server._request_async(
        lambda client: client.text_document_definition_async(
            server._definition_params(loc)
        ),
        lambda result: 1 / 0,
        [],
    )

    assert future.result(10) == []


@pytest.mark.timeout(30)
def test_what_a_stopped_server_leaves_unanswered_is_no_error(session, caplog):
    server, _, _ = session
    assert _wait(lambda: server._client is not None)

    async def cut_off(_client):
        while not server._stopping:
            await asyncio.sleep(0.01)
        raise RuntimeError("Server process 1 exited with return code: -9")

    async def failing(_client):
        raise RuntimeError("a fault")

    server._request_async(failing, lambda result: result, []).result(10)
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == ["language server request failed"]
    caplog.clear()
    future = server._request_async(cut_off, lambda result: result, [])
    server.stop()
    assert future.result(1) == []
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


@pytest.mark.timeout(30)
def test_shutdown_resolves_tracked_pending_requests(project):
    server = LspSession(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        project,
        {},
        lambda *args: None,
        lambda status: None,
    )
    server.start()
    try:
        assert _wait(lambda: server._connecting is not None)
        future: concurrent.futures.Future = concurrent.futures.Future()
        server._pending.append((future, []))

        server.stop()

        assert future.result(1) == []
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_an_in_flight_request_resolves_on_stop(project):
    script = project / "slow_server.py"
    script.write_text(SLOW_SERVER)
    server = LspSession(
        [sys.executable, str(script)],
        project,
        {},
        lambda *args: None,
        lambda status: None,
    )
    server.start()
    try:
        server.open("a.py", "python", CONTENT, 0)
        assert _wait(lambda: server._client is not None)
        future = server.definition_async(
            Location("a.py", Range(Position(1, 0), Position(1, 0)))
        )
        time.sleep(0.2)

        server.stop()

        assert future.result(2) == []
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_declaration_returns_the_fixed_location(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.c", Range(Position(0, 0), Position(0, 1)))

        assert server.declaration_async(at).result(5) == [
            Location("a.c", Range(Position(1, 4), Position(1, 5)))
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_references_return_the_fixed_locations(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.c", Range(Position(0, 0), Position(0, 1)))

        assert server.references_async(at).result(5) == [
            Location("a.c", Range(Position(1, 4), Position(1, 5))),
            Location("b.c", Range(Position(0, 0), Position(0, 1))),
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_rename_converts_the_changes_of_every_file(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.c", Range(Position(0, 4), Position(0, 5)))

        edits = server.rename_async(at, "b").result(5)

        assert edits == [
            TextEdit("a.c", Range(Position(0, 4), Position(0, 5)), "b"),
            TextEdit("b.c", Range(Position(0, 0), Position(0, 1)), "b"),
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_rename_uses_document_changes_and_keeps_file_operations(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\nint y;\n", 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.c", Range(Position(1, 4), Position(1, 5)))

        edits = server.rename_async(at, "c").result(5)

        assert edits == [
            TextEdit("a.c", Range(Position(1, 0), Position(1, 2)), "c"),
            FileChange("create", "c.c"),
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_a_renamed_file_gives_the_edits_of_the_files_that_import_it(project):
    server = _fixed_session(project, renames_files=True)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)

        edits = server.file_moved_async("lib/a.c", "lib/n.c").result(5)

        assert edits == [TextEdit("b.c", Range(Position(0, 1), Position(0, 1)), "new")]
        asked = json.loads((project / "renames.log").read_text().splitlines()[0])["files"]
        assert asked == [{"oldUri": from_fs_path(str(project / "lib/a.c")), "newUri": from_fs_path(str(project / "lib/n.c"))}]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_a_server_that_does_not_follow_renames_is_not_asked(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        assert server.file_moved_async("a.c", "n.c").result(5) == []
        assert not (project / "renames.log").exists()
    finally:
        server.stop()


RUST_SERVER = FAKE_SERVER[: FAKE_SERVER.index("while True:\n    message = read_message()")] + """
from pygls.uris import from_fs_path

project = sys.argv[1]
asked_log = project + "/asked.log"
ready = "--ready" in sys.argv
asked = 0


def change(path, new):
    return {
        "textDocument": {"uri": from_fs_path(path), "version": None},
        "edits": [{"range": {"start": {"line": 0, "character": 4},
                             "end": {"line": 0, "character": 10}}, "newText": new}],
    }


def priming(kind):
    return {"token": "rustAnalyzer/cachePriming", "value": {"kind": kind, "title": "priming"}}


while (message := read_message()) is not None:
    method = message.get("method")
    if method == "initialize":
        filters = {"filters": [{"pattern": {"glob": "**/*"}}]}
        send({"jsonrpc": "2.0", "id": message["id"],
              "result": {"capabilities": {"workspace": {"fileOperations": {"willRename": filters}}}}})
    elif method == "initialized" and ready:
        send({"jsonrpc": "2.0", "method": "$/progress", "params": priming("end")})
    elif method == "workspace/willRenameFiles":
        asked += 1
        with open(asked_log, "a", encoding="utf-8") as told:
            told.write(method + "\\n")
        if ready:
            send({"jsonrpc": "2.0", "id": message["id"], "result": None})
        elif asked == 1:
            send({"jsonrpc": "2.0", "id": message["id"], "result": None})
            send({"jsonrpc": "2.0", "method": "$/progress", "params": priming("begin")})
        elif asked == 2:
            send({"jsonrpc": "2.0", "id": message["id"], "result": None})
            send({"jsonrpc": "2.0", "method": "$/progress", "params": priming("end")})
        else:
            answer = {"documentChanges": [change(project + "/src/main.rs", "forms")]}
            send({"jsonrpc": "2.0", "id": message["id"], "result": answer})
"""


def _rust_session(project, ready=False):
    script = project / "rust_server.py"
    script.write_text(RUST_SERVER)
    args = [sys.executable, str(script), str(project)] + (["--ready"] if ready else [])
    server = LspSession(args, project, {}, lambda *args2: None, lambda status: None, language="rust")
    server.start()
    return server


@pytest.mark.timeout(30)
def test_a_rust_rename_is_asked_again_until_the_server_has_read_the_project(project):
    (project / "src").mkdir()
    (project / "src" / "shapes.rs").write_text("pub fn area() {}\n")
    (project / "src" / "main.rs").write_text("mod shapes;\n")
    server = _rust_session(project)
    try:
        server.open("src/shapes.rs", "rust", "pub fn area() {}\n", 0)
        assert _wait(lambda: server._client is not None)

        edits = server.file_moved_async("src/shapes.rs", "src/forms.rs").result(20)

        assert edits == [TextEdit("src/main.rs", Range(Position(0, 4), Position(0, 10)), "forms")]
        assert len((project / "asked.log").read_text().splitlines()) == 3
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_a_rust_server_that_is_ready_and_says_nothing_is_asked_once(project):
    (project / "src").mkdir()
    (project / "src" / "shapes.rs").write_text("pub fn area() {}\n")
    server = _rust_session(project, ready=True)
    try:
        server.open("src/shapes.rs", "rust", "pub fn area() {}\n", 0)
        assert _wait(lambda: server._rust_ready())

        assert server.file_moved_async("src/shapes.rs", "src/forms.rs").result(5) == []
        assert (project / "asked.log").read_text().splitlines() == ["workspace/willRenameFiles"]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_rename_raises_the_servers_reason_when_it_refuses(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.c", Range(Position(0, 4), Position(0, 5)))

        with pytest.raises(RenameError) as raised:
            server.rename_async(at, "d").result(5)

        assert str(raised.value) == "cannot rename this symbol"
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_formatting_sends_the_options_and_converts_the_answer(project):
    server = _fixed_session(project, formatting=True)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        log = project / "formatting.log"

        edits = server.formatting_async("a.c", 4, False).result(5)

        assert edits == [
            TextEdit("a.c", Range(Position(0, 0), Position(0, 3)), "fmt"),
        ]
        params = json.loads(log.read_text().splitlines()[0])
        assert params["options"] == {"tabSize": 4, "insertSpaces": False}
        assert params["textDocument"]["uri"] == from_fs_path(str(project / "a.c"))
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_formatting_some_lines_names_them(project):
    server = _fixed_session(project, formatting=True)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        assert server.formatting_async("a.c", 4, False, Range(Position(0, 0), Position(0, 6))).result(5)
        params = json.loads((project / "formatting.log").read_text().splitlines()[0])
        assert params["range"] == {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 6}}
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_formatting_answers_empty_when_the_server_answers_none(project):
    server = _fixed_session(project, formatting=True)
    try:
        server.open("b.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)

        assert server.formatting_async("b.c", 4, False).result(5) == []
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_formatting_sends_nothing_when_the_server_cannot_format(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)

        assert server.formatting_async("a.c", 4, False).result(5) == []
        assert not (project / "formatting.log").exists()
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_code_actions_carry_the_range_and_the_line_diagnostics(project):
    server = _fixed_session(project, quick_fixes=True)
    try:
        server.open("a.c", "c", "int x;\nint y;\nbroken\n", 0)
        assert _wait(lambda: server._client is not None)
        assert _wait(lambda: len(server._published.get("a.c", [])) == 2), (
            server._published
        )
        at = Location("a.c", Range(Position(2, 0), Position(2, 1)))

        server.code_actions_async(at).result(5)

        params = json.loads((project / "codeactions.log").read_text().splitlines()[0])
        assert params["range"] == {
            "start": {"line": 2, "character": 0},
            "end": {"line": 2, "character": 1},
        }
        [diagnostic] = params["context"]["diagnostics"]
        assert diagnostic["range"]["start"]["line"] == 2
        # the server's own object goes out, not our Diagnostic: data survives
        assert diagnostic["data"] == {"kind": "unused"}
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_code_actions_convert_skip_and_order_preferred_first(project):
    server = _fixed_session(project, quick_fixes=True)
    try:
        server.open("a.c", "c", "int x;\nint y;\nbroken\n", 0)
        assert _wait(lambda: server._client is not None)
        assert _wait(lambda: len(server._published.get("a.c", [])) == 2), (
            server._published
        )
        at = Location("a.c", Range(Position(2, 0), Position(2, 1)))

        actions = server.code_actions_async(at).result(5)

        assert actions == [
            CodeAction(
                "Best fix",
                "quickfix",
                True,
                [TextEdit("a.c", Range(Position(1, 0), Position(1, 0)), "fixed\n")],
            ),
            CodeAction(
                "Add include",
                "quickfix",
                False,
                [
                    TextEdit(
                        "a.c",
                        Range(Position(0, 0), Position(0, 0)),
                        "#include <stdio.h>\n",
                    )
                ],
            ),
            CodeAction(
                "Move to a file",
                "refactor.move",
                False,
                [
                    FileChange("create", "new.c", lenient=True),
                    TextEdit("new.c", Range(Position(0, 0), Position(0, 1)), "moved"),
                    FileChange("rename", "b.c", "c.c"),
                    FileChange("delete", "d.c"),
                ],
            ),
            CodeAction(
                "Remove import",
                "refactor.rewrite",
                False,
                [TextEdit("a.c", Range(Position(2, 0), Position(2, 9)), "")],
            ),
        ]
        resolved = json.loads((project / "resolve.log").read_text().splitlines()[0])
        assert resolved["title"] == "Remove import"
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_a_command_the_server_runs_answers_with_its_edits(project):
    server = _fixed_session(project, quick_fixes=True, commands=True)
    try:
        server.open("a.c", "c", "int x;\nint y;\nbroken\n", 0)
        assert _wait(lambda: server._client is not None)
        actions = server.code_actions_async(Location("a.c", Range(Position(2, 0), Position(2, 1)))).result(5)
        [tool] = [action for action in actions if action.title == "Run tool"]
        assert (tool.command, tool.edits) == (ServerCommand("run.tool"), [])
        assert server.run_command_async(tool.command).result(5) == [
            TextEdit("a.c", Range(Position(0, 0), Position(0, 1)), "ran"),
            FileChange("create", "new.c"),
        ]
        answers = [json.loads(line)["applied"] for line in (project / "applied.log").read_text().splitlines()]
        assert answers == [True, True]
        with pytest.raises(CommandError, match="no such place"):
            server.run_command_async(ServerCommand("run.tool", ({"at": 1},))).result(5)
    finally:
        server.stop()


@pytest.mark.skipif(shutil.which("clangd") is None, reason="no clangd here")
@pytest.mark.timeout(60)
def test_clangd_extracts_a_function(project):
    code = "int f(int a) {\n  int b = a * 2;\n  b += 3;\n  b *= 2;\n  return b;\n}\n"
    (project / "x.cpp").write_text(code)
    server = LspSession(["clangd"], project, {}, lambda *a: None, lambda *a: None)
    server.start()
    try:
        server.open("x.cpp", "cpp", code, 0)
        assert _wait(lambda: server._client is not None, 20)
        body = Location("x.cpp", Range(Position(2, 2), Position(3, 9)))
        found = []
        assert _wait(lambda: found.extend(server.code_actions_async(body).result(20)) or found, 30)
        [extract] = [action for action in found if action.title == "Extract to function"]
        edits = server.run_command_async(extract.command).result(20)
        assert any("extracted" in edit.new_text for edit in edits)
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_code_actions_give_empty_and_send_nothing_without_the_capability(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.c", Range(Position(0, 0), Position(0, 1)))

        assert server.code_actions_async(at).result(5) == []
        assert not (project / "codeactions.log").exists()
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_switch_source_header_returns_the_header_path(project):
    server = _fixed_session(project)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)

        assert server.switch_source_header_async("a.c").result(5) == "a.h"
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_switch_source_header_gives_none_when_the_server_errors(project):
    server = _fixed_session(project, switch_error=True)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)

        assert server.switch_source_header_async("a.c").result(5) is None
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_document_symbols_flatten_the_tree_parents_before_children(project):
    server = _fixed_session(project)
    try:
        server.open("a.py", "python", CONTENT, 0)
        assert _wait(lambda: server._client is not None)

        symbols = server.document_symbols_async("a.py").result(5)

        assert symbols == [
            Symbol(
                "A",
                "class",
                Location("a.py", Range(Position(0, 6), Position(0, 7))),
                extent=Range(Position(0, 0), Position(2, 0)),
            ),
            Symbol(
                "run",
                "method",
                Location("a.py", Range(Position(1, 13), Position(1, 16))),
                "A",
                Range(Position(1, 4), Position(2, 0)),
            ),
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_document_symbols_take_the_flat_list_when_the_server_gives_one(project):
    server = _fixed_session(project)
    try:
        server.open("c.py", "python", "def f():\n    g = 1\n", 0)
        assert _wait(lambda: server._client is not None)

        symbols = server.document_symbols_async("c.py").result(5)

        assert symbols == [
            Symbol(
                "g",
                "function",
                Location("c.py", Range(Position(4, 4), Position(4, 5))),
                "f",
            ),
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_workspace_symbols_come_back_with_paths_and_ranges(project):
    server = _fixed_session(project)
    try:
        server.open("a.py", "python", CONTENT, 0)
        assert _wait(lambda: server._client is not None)

        symbols = server.workspace_symbols_async("h").result(5)

        assert symbols == [
            Symbol(
                "h",
                "function",
                Location("d.py", Range(Position(2, 0), Position(2, 1))),
                "m",
            ),
            Symbol(
                "W",
                "class",
                Location("e.py", Range(Position(0, 0), Position(0, 1))),
            ),
        ]
    finally:
        server.stop()


def test_a_rangeless_symbol_location_becomes_the_empty_range():
    item = types.WorkspaceSymbol(
        name="W",
        kind=types.SymbolKind.Class,
        location=types.LocationUriOnly(uri="file:///project/e.py"),
    )

    symbol = _workspace_symbol(item, _Places(pathlib.Path("/project")))

    assert symbol == Symbol(
        "W", "class", Location("e.py", Range(Position(0, 0), Position(0, 0)))
    )


def test_an_unknown_symbol_kind_becomes_symbol():
    assert _symbol_kind(types.SymbolKind.Class) == "class"
    assert _symbol_kind(99) == "symbol"


def test_the_client_says_it_takes_code_action_objects_and_resolves_their_edit(tmp_path):
    session = LspSession(
        ["no-such-server"], tmp_path, {}, lambda *a: None, lambda *a: None
    )
    code_action = session._initialize_params().capabilities.text_document.code_action
    kinds = code_action.code_action_literal_support.code_action_kind.value_set
    assert types.CodeActionKind.QuickFix in kinds
    assert "edit" in code_action.resolve_support.properties
    assert code_action.data_support


CELLS_ONLY_SELECTOR = {
    "notebookDocumentSync": {"notebookSelector": [{"cells": [{"language": "python"}]}]}
}


def test_a_cells_only_notebook_selector_structures():
    from candide.lsp.session import _converter

    result = _converter().structure(
        {"capabilities": CELLS_ONLY_SELECTOR}, types.InitializeResult
    )

    selector = result.capabilities.notebook_document_sync.notebook_selector[0]
    assert selector.notebook is None


def test_a_notebook_selector_filter_structures_by_its_keys():
    from candide.lsp.session import _converter

    selectors = [
        {"notebook": "jupyter", "cells": [{"language": "python"}]},
        {"notebook": {"scheme": "file"}, "cells": [{"language": "python"}]},
    ]
    result = _converter().structure(
        {"capabilities": {"notebookDocumentSync": {"notebookSelector": selectors}}},
        types.InitializeResult,
    )

    chosen = result.capabilities.notebook_document_sync.notebook_selector
    assert chosen[0].notebook == "jupyter"
    assert chosen[1].notebook == types.NotebookDocumentFilterScheme(scheme="file")


@pytest.mark.timeout(60)
def test_a_server_advertising_a_cells_only_notebook_selector_initializes(project):
    script = project / "fake_server.py"
    script.write_text(
        FAKE_SERVER.replace(
            '"result": {"capabilities": {}}',
            '"result": {"capabilities": %r}' % CELLS_ONLY_SELECTOR,
        )
    )
    log = project / "opened.log"
    server = LspSession(
        [sys.executable, str(script), str(log)],
        project,
        {},
        lambda *args: None,
        lambda status: None,
    )
    try:
        server.start()
        server.open("a.py", "python", CONTENT, 0)
        assert _wait(lambda: log.exists() and log.read_text().splitlines())
    finally:
        server.stop()


def _fixed_item(name, kind, path, line):
    return HierarchyItem(
        name,
        kind,
        Location(path, Range(Position(line, 4), Position(line, 5))),
        f"detail of {name}",
    )


def _hierarchy_at(project, **options):
    server = _fixed_session(project, **options)
    server.open("a.c", "c", "int x;\n", 0)
    assert _wait(lambda: server._client is not None)
    return server, Location("a.c", Range(Position(2, 4), Position(2, 4)))


@pytest.mark.timeout(30)
def test_incoming_calls_return_the_callers_with_their_sites(project):
    server, at = _hierarchy_at(project, hierarchy=True)
    try:
        assert server.incoming_calls_async(at).result(5) == [
            Call(
                _fixed_item("caller", "function", "b.c", 5),
                (Range(Position(6, 1), Position(6, 2)),),
            )
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_outgoing_calls_return_the_callees_with_their_sites(project):
    server, at = _hierarchy_at(project, hierarchy=True)
    try:
        assert server.outgoing_calls_async(at).result(5) == [
            Call(
                _fixed_item("callee", "method", "a.c", 8),
                (
                    Range(Position(3, 2), Position(3, 3)),
                    Range(Position(4, 2), Position(4, 3)),
                ),
            )
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_supertypes_and_subtypes_return_the_fixed_items(project):
    server, at = _hierarchy_at(project, hierarchy=True)
    try:
        assert server.supertypes_async(at).result(5) == [
            _fixed_item("Base", "class", "b.c", 1)
        ]
        assert server.subtypes_async(at).result(5) == [
            _fixed_item("Derived", "class", "c.c", 1),
            _fixed_item("Other", "class", "d.c", 2),
        ]
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_no_item_at_the_position_gives_an_empty_list(project):
    server, _ = _hierarchy_at(project, hierarchy=True)
    nothing = Location("a.c", Range(Position(9, 0), Position(9, 0)))
    try:
        assert server.incoming_calls_async(nothing).result(5) == []
        assert server.subtypes_async(nothing).result(5) == []
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_a_server_without_the_capability_is_unavailable(project):
    server, at = _hierarchy_at(project)
    try:
        for ask in (
            server.incoming_calls_async,
            server.outgoing_calls_async,
            server.subtypes_async,
        ):
            with pytest.raises(Unavailable):
                ask(at).result(5)
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_an_error_reply_is_unavailable_with_the_servers_message(project):
    server, at = _hierarchy_at(project, hierarchy=True, hierarchy_error=True)
    try:
        with pytest.raises(Unavailable, match="boom"):
            server.incoming_calls_async(at).result(5)
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_a_stopped_session_is_unavailable(project):
    server, at = _hierarchy_at(project, hierarchy=True)
    server.stop()

    with pytest.raises(Unavailable):
        server.outgoing_calls_async(at).result(5)


def test_the_client_says_it_takes_call_and_type_hierarchy(tmp_path):
    session = LspSession(
        ["no-such-server"], tmp_path, {}, lambda *a: None, lambda *a: None
    )
    text_document = session._initialize_params().capabilities.text_document
    assert text_document.call_hierarchy is not None
    assert text_document.type_hierarchy is not None


HIERARCHY_PY = "def a():\n    pass\n\n\ndef b():\n    a()\n\n\nclass Base:\n    pass\n\n\nclass Derived(Base):\n    pass\n"


@pytest.mark.timeout(60)
def test_basedpyright_incoming_calls_of_a_are_b(project):
    (project / "a.py").write_text(HIERARCHY_PY)
    server = LspSession(_langserver(), project, {}, lambda *a: None, lambda *a: None)
    server.start()
    try:
        server.open("a.py", "python", HIERARCHY_PY, 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.py", Range(Position(0, 4), Position(0, 4)))

        calls = _wait(lambda: server.incoming_calls_async(at).result(10))

        assert [call.item.name for call in calls] == ["b"]
        assert calls[0].sites == (Range(Position(5, 4), Position(5, 5)),)
    finally:
        server.stop()


def _supertypes_answer(project, text, line):
    (project / "a.py").write_text(text)
    server = LspSession(_langserver(), project, {}, lambda *a: None, lambda *a: None)
    server.start()
    try:
        server.open("a.py", "python", text, 0)
        assert _wait(lambda: server._client is not None)
        at = Location("a.py", Range(Position(line, 6), Position(line, 6)))
        return server.supertypes_async(at).result(15)
    finally:
        server.stop()


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_come_from_the_class_bases(project):
    bases = _supertypes_answer(project, HIERARCHY_PY, 12)

    assert bases == [
        HierarchyItem(
            "Base", "class", Location("a.py", Range(Position(8, 6), Position(8, 10)))
        )
    ]


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_of_a_multi_line_generic_class_statement(project):
    text = (
        "from typing import Generic, TypeVar\n"
        "T = TypeVar('T')\n"
        "class Base:\n    pass\n"
        "class A(\n    Base,\n    Generic[T],\n):\n    pass\n"
    )

    bases = _supertypes_answer(project, text, 4)

    assert [item.name for item in bases] == ["Base", "Generic"]


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_of_a_subscripted_base(project):
    text = "class Base:\n    pass\nclass A(Base[int]):\n    pass\n"

    assert [i.name for i in _supertypes_answer(project, text, 2)] == ["Base"]


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_with_an_unresolvable_base_are_unavailable(project):
    text = "class A(Missing):\n    pass\n"

    with pytest.raises(Unavailable, match="Missing"):
        _supertypes_answer(project, text, 0)


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_of_a_file_with_a_syntax_error_are_unavailable(project):
    text = "class A(Base:\n    pass\n"

    with pytest.raises(Unavailable, match="parse"):
        _supertypes_answer(project, text, 0)


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_of_a_class_without_bases_are_none(project):
    assert _supertypes_answer(project, "class A:\n    pass\n", 0) == []


@pytest.mark.timeout(60)
def test_basedpyright_supertypes_of_a_line_without_a_class_are_none(project):
    assert _supertypes_answer(project, HIERARCHY_PY, 0) == []


@pytest.mark.timeout(30)
def test_an_unanswered_hierarchy_request_is_unavailable_after_the_timeout(project):
    server, at = _hierarchy_at(project, hierarchy=True, hierarchy_hang=True)
    server._hierarchy_timeout = 0.5
    try:
        with pytest.raises(Unavailable, match="did not answer in 0.5 s"):
            server.incoming_calls_async(at).result(10)
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_an_unreadable_answer_is_unavailable_with_its_own_reason(project):
    server, at = _hierarchy_at(project, hierarchy=True)
    server._hierarchy_item = lambda item: 1 / 0
    try:
        with pytest.raises(Unavailable, match="unreadable"):
            server.supertypes_async(at).result(10)
    finally:
        server.stop()


@pytest.mark.timeout(30)
def test_the_capabilities_are_forgotten_when_the_server_exits(project):
    server, _ = _hierarchy_at(project, hierarchy=True)
    try:
        assert server._capabilities is not None

        server.stop()

        assert server._capabilities is None
    finally:
        server.stop()


needs_clangd = pytest.mark.skipif(shutil.which("clangd") is None, reason="no clangd")

HIERARCHY_CPP = "struct Base {};\nstruct Derived : Base {};\nint f() { return 1; }\nint g() { return f(); }\n"


@needs_clangd
@pytest.mark.timeout(90)
def test_clangd_subtypes_of_the_base_and_outgoing_calls_of_g(project):
    (project / "a.cpp").write_text(HIERARCHY_CPP)
    server = LspSession(
        ["clangd"], project, {}, lambda *a: None, lambda *a: None, language="cpp"
    )
    server.start()
    try:
        server.open("a.cpp", "cpp", HIERARCHY_CPP, 0)
        assert _wait(lambda: server._client is not None)
        base = Location("a.cpp", Range(Position(0, 7), Position(0, 7)))
        g = Location("a.cpp", Range(Position(3, 4), Position(3, 4)))

        subtypes = _wait(lambda: server.subtypes_async(base).result(10))
        callees = _wait(lambda: server.outgoing_calls_async(g).result(10))

        assert [item.name for item in subtypes] == ["Derived"]
        assert [call.item.name for call in callees] == ["f"]
    finally:
        server.stop()


def _progress(kind):
    return types.ProgressParams(
        token="backgroundIndexProgress", value=types.WorkDoneProgressBegin(title="indexing") if kind == "begin" else types.WorkDoneProgressEnd()
    )


def test_clangd_background_index_progress_sets_indexing():
    session = LspSession(["x"], pathlib.Path("."), {}, lambda *a: None, lambda *a: None)
    assert session.indexing is False
    session._on_progress(_progress("begin"))
    assert session.indexing is True
    session._on_progress(_progress("end"))
    assert session.indexing is False


def test_a_server_that_exits_while_indexing_is_not_indexing_any_more():
    from types import SimpleNamespace

    session = LspSession(["x"], pathlib.Path("."), {}, lambda *a: None, lambda *a: None)
    session._on_progress(_progress("begin"))
    session._server_exited(SimpleNamespace(returncode=1))
    assert session.indexing is False


def test_other_progress_tokens_do_not_count_as_indexing():
    session = LspSession(["x"], pathlib.Path("."), {}, lambda *a: None, lambda *a: None)
    session._on_progress(types.ProgressParams(token="other", value=types.WorkDoneProgressBegin(title="x")))
    assert session.indexing is False


def test_wait_connected_times_out_without_a_connection():
    session = LspSession(["x"], pathlib.Path("."), {}, lambda *a: None, lambda *a: None)
    assert session.wait_connected(0.01) is False


SYMBOLS_PY = "class A:\n    def method(self):\n        return 1\n"
SYMBOLS_CPP = "struct A {\n  int method() { return 1; }\n};\n"
_BASEDPYRIGHT = pathlib.Path(sys.executable).with_name("basedpyright-langserver")


def _method_symbol(project, command, name, language, text):
    (project / name).write_text(text)
    server = LspSession(command, project, {}, lambda *a: None, lambda *a: None, language=language)
    server.start()
    try:
        server.open(name, language, text, 0)
        assert _wait(lambda: server._client is not None)
        symbols = _wait(lambda: server.document_symbols_async(name).result(20))
        return next(s for s in symbols if s.name.startswith("method"))
    finally:
        server.stop()


@pytest.mark.skipif(not _BASEDPYRIGHT.exists(), reason="no basedpyright")
@pytest.mark.timeout(90)
def test_basedpyright_names_a_method_at_its_name_with_its_whole_extent(project):
    method = _method_symbol(project, [str(_BASEDPYRIGHT), "--stdio"], "a.py", "python", SYMBOLS_PY)

    assert method.kind == "method"
    assert method.location.range.start == Position(1, 8)
    assert method.extent is not None and method.extent.start == Position(1, 4)


@needs_clangd
@pytest.mark.timeout(90)
def test_clangd_names_a_method_at_its_name_with_its_whole_extent(project):
    method = _method_symbol(project, ["clangd"], "a.cpp", "cpp", SYMBOLS_CPP)

    assert method.kind == "method"
    assert method.location.range.start == Position(1, 6)
    assert method.extent is not None and method.extent.start == Position(1, 2)


def test_problems_are_filed_by_file_however_the_server_writes_the_address(project):
    server = LspSession(["unused"], project, {}, lambda *_: None, lambda _status: None)
    problem = types.Diagnostic(
        range=types.Range(start=types.Position(0, 0), end=types.Position(0, 1)), message="m"
    )
    address = server._uri("a.c").replace("a.c", "%61.c")
    server._diagnostics(types.PublishDiagnosticsParams(uri=address, diagnostics=[problem]))
    assert server._published == {"a.c": [problem]}


@pytest.mark.timeout(60)
def test_what_a_call_takes_and_where_a_name_is_used(session):
    server, _, _ = session
    text = "def area(width, height):\n    return width * height\n\narea(1, 2)\n"
    server.open("a.py", "python", text, 0)
    at = Position(3, 8)

    said = _wait(lambda: server.signature_async(Location("a.py", Range(at, at))).result(20))
    assert said.text[slice(*said.lit)].startswith("height")

    on = Position(3, 1)
    uses = _wait(lambda: server.uses_async(Location("a.py", Range(on, on))).result(20))
    assert sorted(use.start.line for use in uses) == [0, 3]


@pytest.mark.timeout(60)
def test_what_names_are_and_what_the_code_leaves_out(session):
    server, _, _ = session
    text = "class Road:\n    pass\n\ndef area(width):\n    return width\n\nx = area(2)\ny = Road()\n"
    server.open("a.py", "python", text, 0)

    names = _wait(lambda: server.colours_async("a.py").result(20))
    assert {(name.line, name.characters, name.kind) for name in names} >= {(0, (6, 10), "class"), (3, (4, 8), "function"), (7, (4, 8), "class")}
    hints = _wait(lambda: server.hints_async("a.py", 9).result(20))
    assert {(hint.at, hint.text) for hint in hints} >= {(Position(7, 1), ": Road"), (Position(6, 9), "width=")}


def test_the_colours_of_a_server_that_ends_as_it_answers_are_those_it_said(project, monkeypatch):
    server = LspSession([sys.executable, "-c", ""], project, {}, lambda *_all: None, lambda _text: None)
    legend = types.SemanticTokensLegend(token_types=["class"], token_modifiers=[])
    server._capabilities = types.ServerCapabilities(semantic_tokens_provider=types.SemanticTokensOptions(legend=legend, full=True))

    class Client:
        async def text_document_semantic_tokens_full_async(self, _params):
            server._capabilities = None
            return types.SemanticTokens(data=[0, 6, 4, 0, 0])

    monkeypatch.setattr(server, "_request_async", lambda request, convert, _default, **_how: convert(asyncio.run(request(Client()))))
    assert server.colours_async("a.py") == [Coloured(0, (6, 10), "class")]


def test_the_places_of_coloured_names_are_counted_from_the_one_before():
    data = [0, 4, 3, 0, 0, 0, 5, 2, 1, 0, 2, 1, 6, 0, 0, 0, 9, 1, 7, 0]
    assert _coloured(data, ["class", "function"]) == [
        Coloured(0, (4, 7), "class"),
        Coloured(0, (9, 11), "function"),
        Coloured(2, (1, 7), "class"),
    ]


def test_a_hint_in_parts_with_room_round_it():
    parts = [types.InlayHintLabelPart(": "), types.InlayHintLabelPart("Road")]
    assert _hint(types.InlayHint(types.Position(1, 2), parts, padding_right=True)) == Hint(Position(1, 2), ": Road ")


def test_a_completion_says_whether_it_has_places_to_fill_in():
    def one(**what):
        return _completions([types.CompletionItem("area", **what)], "file:///p/a.py", _Places(pathlib.Path("/p")))[0]

    assert one(insert_text="area($1)$0", insert_text_format=types.InsertTextFormat.Snippet) == Completion("area", "area($1)$0", "", True)
    assert not one(insert_text="area").snippet


def test_a_completion_brings_what_its_name_needs_and_says_from_where():
    def one(label, **what):
        return _completions([types.CompletionItem(label, **what)], "file:///p/a.py", _Places(pathlib.Path("/p")))[0]

    top = types.Range(types.Position(1, 0), types.Position(1, 0))
    python = one("sqrt", detail="Auto-import", label_details=types.CompletionItemLabelDetails(description="math"),
                 additional_text_edits=[types.TextEdit(top, "from math import sqrt\n")])
    assert python.edits == (TextEdit("a.py", Range(Position(1, 0), Position(1, 0)), "from math import sqrt\n"),)
    assert python.detail == "Auto-import math" and python.asked_later is None

    cpp = one("\u2022vector<typename Tp>", insert_text="vector<${1:typename Tp}>", additional_text_edits=[types.TextEdit(top, "#include <vector>\n")])
    assert (cpp.label, cpp.detail) == ("vector<typename Tp>", "#include <vector>")

    assert one("myHelper", data=1, detail="./b").asked_later.label == "myHelper"
    assert one("myHelper").asked_later is None
    assert one(" size").label == "size" and one("\u2022").label == "\u2022"


def test_a_completion_has_its_documentation():
    def one(**what):
        return _completions([types.CompletionItem("area", **what)], "file:///p/a.go", _Places(pathlib.Path("/p")))[0]

    markdown = types.MarkupContent(types.MarkupKind.Markdown, "The *area*.\n")
    assert one(documentation=markdown, detail="func(a int) int").about == "```go\nfunc(a int) int\n```\n\nThe *area*."
    assert one(documentation=markdown, detail="int").about == "The *area*."
    assert one(documentation="a_b * c\n```").about == "```text\na_b * c\n'''\n```"
    signed = types.MarkupContent(types.MarkupKind.Markdown, "```go\nfunc(a int) int\n```")
    assert one(documentation=signed, detail="func(a int) int").about == signed.value
    later = one(detail="func(a int) int")
    assert later.about == "" and later.about_later.label == "area" and one(documentation="x").about_later is None


def test_completions_are_in_the_order_the_server_means():
    items = [types.CompletionItem("__init__", sort_text="z"), types.CompletionItem("b"), types.CompletionItem("size", sort_text="a")]
    assert [each.label for each in _completions(items, "file:///p/a.py", _Places(pathlib.Path("/p")))] == ["size", "b", "__init__"]


def test_a_servers_answer_about_a_call():
    def shown(parameters, active=None, signatures=1, note=None):
        one = types.SignatureInformation("f(x: int, int y)", note, [types.ParameterInformation(label) for label in parameters])
        return _signature(types.SignatureHelp([one] * signatures, 0, active))

    assert shown(["x: int", "int y"], 1) == Signature("f(x: int, int y)", (10, 15))
    assert shown([(2, 8), (10, 15)], 0) == Signature("f(x: int, int y)", (2, 8))
    assert shown(["x: int"], 4, signatures=3).note == "1 of 3"
    assert shown([], None, note="Adds\nboth.\n\nAnd more.").note == "Adds both."
    assert _signature(None) is None and _signature(types.SignatureHelp([])) is None


@pytest.mark.timeout(30)
@pytest.mark.parametrize("able", [True, False])
def test_selection_ranges_come_smallest_first_from_a_server_that_has_them(project, able):
    server = _fixed_session(project, selection_ranges=able)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)

        def span(first, last):
            return Range(Position(0, first), Position(0, last))

        answer = server.selection_ranges_async("a.c", [Position(0, 4), Position(0, 1)]).result(5)
        assert answer == ([[span(4, 5), span(0, 6)], [span(1, 2), span(0, 6)]] if able else [])
    finally:
        server.stop()


@pytest.mark.timeout(30)
@pytest.mark.parametrize(("how", "written"), [("edit", "sorted"), ("command", "ran"), ("none", None)])
def test_organize_imports_is_the_servers_own_action_for_it(project, how, written):
    server = _fixed_session(project, imports=how)
    try:
        server.open("a.c", "c", "int x;\n", 0)
        assert _wait(lambda: server._client is not None)
        whole = Location("a.c", Range(Position(0, 0), Position(1, 0)))

        changes = server.organize_imports_async(whole).result(5)

        assert [change.new_text for change in changes if isinstance(change, TextEdit)] == ([written] if written else [])
        asked = json.loads((project / "codeactions.log").read_text().splitlines()[0])
        assert asked["context"]["only"] == ["source.organizeImports"]
    finally:
        server.stop()


IN_ORDER_SERVER = FAKE_SERVER[: FAKE_SERVER.index("while True:\n    message = read_message()")] + """
while (message := read_message()) is not None:
    with open(log, "a", encoding="utf-8") as told:
        told.write(message.get("method", "") + "\\n")
    if "id" in message and "method" in message:
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {}} if message["method"] == "initialize" else {"label": "a"}})
"""


@pytest.mark.timeout(60)
def test_a_question_reaches_the_server_before_the_change_made_after_it(tmp_path):
    (tmp_path / "server.py").write_text(IN_ORDER_SERVER, encoding="utf-8")
    log = tmp_path / "log"
    server = LspSession([sys.executable, str(tmp_path / "server.py"), str(log)], tmp_path, {}, lambda *_: None, lambda *_: None)
    server.start()
    try:
        server.open("a.py", "python", "a", 0)
        assert _wait(lambda: log.exists() and "textDocument/didOpen" in log.read_text())
        server._loop.call_soon_threadsafe(time.sleep, 0.3)  # both wait for its thread
        asked = server.completion_edits_async("a.py", Completion("a", asked_later=types.CompletionItem("a")))
        server.change("a.py", "ab", 1)
        assert asked.result(20) == []
        told = _wait(lambda: (lines := log.read_text().split()) and "textDocument/didChange" in lines and lines)
        assert told.index("completionItem/resolve") < told.index("textDocument/didChange")
    finally:
        server.stop()


ASKING_SERVER = FAKE_SERVER[: FAKE_SERVER.index("while True:\n    message = read_message()")] + """
ASKED = ("client/registerCapability", {"registrations": [{"id": "a", "method": "workspace/didChangeWatchedFiles"}]}), (
    "client/unregisterCapability", {"unregisterations": [{"id": "a", "method": "workspace/didChangeWatchedFiles"}]}), (
    "window/showMessageRequest", {"type": 3, "message": "Which?", "actions": [{"title": "One"}]})

while (message := read_message()) is not None:
    if message.get("method") == "initialize":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {}}})
    elif message.get("method") == "initialized":
        for number, (method, params) in enumerate(ASKED):
            send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
    elif "method" not in message:
        with open(log, "a", encoding="utf-8") as told:
            told.write(json.dumps(message.get("error", "accepted")) + "\\n")
"""


@pytest.mark.timeout(60)
def test_what_a_server_asks_for_itself_is_accepted(tmp_path):
    """neocmakelsp ends when its watch of files is refused."""
    (tmp_path / "server.py").write_text(ASKING_SERVER, encoding="utf-8")
    log = tmp_path / "log"
    server = LspSession([sys.executable, str(tmp_path / "server.py"), str(log)], tmp_path, {}, lambda *_: None, lambda *_: None)
    server.start()
    try:
        assert _wait(lambda: log.exists() and log.read_text().count("\n") == 3)
        assert log.read_text().splitlines() == ['"accepted"'] * 3
    finally:
        server.stop()


_ENDS_WHEN_ASKED = FAKE_SERVER.replace("    elif method == \"textDocument/didOpen\":", """    elif method in ("workspace/didChangeWatchedFiles", "workspace/symbol", "textDocument/references", "textDocument/declaration"):
        with open(log, "a", encoding="utf-8") as opened:
            opened.write("ended by " + method + "\\n")
        break
    elif method == "textDocument/didOpen":""", 1).replace('"result": {"capabilities": {}}', '"result": {"capabilities": {"workspaceSymbolProvider": True}}')


@pytest.mark.timeout(30)
def test_a_server_is_never_sent_what_makes_it_end(project):
    script, log = project / "fake_server.py", project / "opened.log"
    script.write_text(_ENDS_WHEN_ASKED)
    cannot = ["workspace/didChangeWatchedFiles", "workspace/symbol"]
    server = LspSession([sys.executable, str(script), str(log)], project, {}, lambda *_args: None, lambda _status: None, cannot=cannot)
    try:
        server.start()
        server.open("a.py", "python", CONTENT, 0)
        assert _wait(lambda: log.exists())
        at = Location("a.py", Range(Position(0, 0), Position(0, 0)))
        server.files_changed({"a.py": "Changed"})
        assert [server.workspace_symbols_async("a").result(5), server.references_async(at).result(5), server.declaration_async(at).result(5)] == [[], [], []]
        server.open("b.py", "python", "b = 2\n", 0)
        assert _wait(lambda: len(log.read_text().splitlines()) == 2) and "ended" not in log.read_text()
    finally:
        server.stop()


DROPPING_SERVER = FAKE_SERVER[: FAKE_SERVER.index("while True:\n    message = read_message()")] + """
asked = 0
while (message := read_message()) is not None:
    method = message.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {"documentSymbolProvider": True}}})
    elif method == "textDocument/documentSymbol":
        asked += 1
        with open(log, "w", encoding="utf-8") as opened:
            opened.write(str(asked))
        if asked < 3 or "always" in sys.argv:
            send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32801, "message": "the document was modified"}})
        else:
            place = {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}}
            send({"jsonrpc": "2.0", "id": message["id"], "result": [{"name": "f", "kind": 12, "range": place, "selectionRange": place}]})
    elif method == "shutdown":
        send({"jsonrpc": "2.0", "id": message["id"], "result": None})
    elif method == "exit":
        break
"""


@pytest.mark.parametrize("how, edited, names, asked", [
    ((), "", ["f"], 3), (("always",), "", [], 4), (("always",), "a.py", [], 1), ((), "b.py", ["f"], 3),
])
def test_a_question_the_server_dropped_is_asked_again_unless_the_text_changed(project, how, edited, names, asked):
    """clangd drops those of a file whose command it is told: the Outline said that nothing was in it."""
    (project / "dropping.py").write_text(DROPPING_SERVER)
    log = project / "asked"
    session = LspSession([sys.executable, str(project / "dropping.py"), str(log), *how], project, {}, lambda *_said: None, lambda _status: None)
    session.start()
    try:
        session.open("a.py", "python", CONTENT, 1)
        session.open("b.py", "python", CONTENT, 1)
        assert _wait(session._connected.is_set)
        answer = session.document_symbols_async("a.py")
        if edited:
            session.change(edited, CONTENT + "#", 2)
        assert [each.name for each in answer.result(15)] == names
        assert log.read_text() == str(asked)
    finally:
        session.stop()
