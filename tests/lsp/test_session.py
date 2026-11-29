import pathlib
import shutil
import sys
import time

import pytest

from candide.core.location import Location, Position, Range
from candide.lsp.session import LspSession

CONTENT = 'x: int = "a"\ndef f():\n    return 1\nf()\n'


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
        assert len(statuses) == 1
        assert statuses[0].startswith("python language server unavailable:")
    finally:
        server.stop()
