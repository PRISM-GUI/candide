"""The real C++ adapters: gdb and lldb-dap debugging a tiny C program, through the entries of
cpp.toml. Each is skipped where its tool is missing (gdb before 14 has no DAP)."""

import pathlib
import re
import shutil
import subprocess
import time

import pytest

from candide.core import debug_adapters
from candide.core.breakpoints import Breakpoints
from candide.core.languages import Languages
from candide.dap.session import DebugSession

PROGRAM = """#include <stdio.h>
int main(void) {
    int answer = 42;
    printf("%d\\n", answer);
    return 0;
}
"""
BREAK_LINE = 3  # 0-based: the printf, after answer is set


def _gdb_has_dap() -> bool:
    gdb = shutil.which("gdb")
    if gdb is None:
        return False
    first = subprocess.run([gdb, "--version"], capture_output=True, text=True, check=False).stdout
    versions = re.findall(r"(\d+)\.\d+", first.splitlines()[0] if first else "")
    return bool(versions) and int(versions[-1]) >= 14  # "GNU gdb (GDB for Arm 2.0) 14.1": the last


def _can_trace() -> bool:
    """False in a container that forbids ptrace (no debugger can stop a program there)."""
    run = subprocess.run(
        ["gdb", "-batch", "-ex", "run", "/bin/true"], capture_output=True, text=True, check=False
    )
    return "ptrace: Operation not permitted" not in run.stdout + run.stderr


def _starts(program: str) -> bool:
    """Installed, and with every library it needs (LLVM's own Windows build wants another Python)."""
    return shutil.which(program) is not None and subprocess.run([program, "--help"], capture_output=True).returncode == 0


_AVAILABLE = {
    "gdb": _gdb_has_dap() and shutil.which("cc") is not None and _can_trace(),
    "lldb-dap": _starts("lldb-dap") and shutil.which("cc") is not None,
}


def _wait(condition, seconds=60.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def _built(folder: pathlib.Path) -> pathlib.Path:
    source = folder / "main.c"
    source.write_text(PROGRAM, encoding="utf-8")
    executable = folder / "main"
    subprocess.run(["cc", "-g", "-O0", str(source), "-o", str(executable)], check=True)
    return executable


def _locals(session: DebugSession, frame_id: int) -> dict[str, str]:
    found = {}
    for scope in session.scopes(frame_id).result(30):
        for variable in session.variables(scope.ref).result(30):
            found[variable.name] = variable.value
    return found


@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
def test_the_adapter_stops_at_a_breakpoint_shows_a_local_and_runs_to_the_end(tmp_path, name):
    if not _AVAILABLE[name]:
        pytest.skip(f"{name} (with DAP) or cc is not installed, or ptrace is not permitted")
    executable = _built(tmp_path)
    debugger = next(each for each in Languages.load_builtin().get("cpp").debuggers if each.name == name)
    launch = debug_adapters.fill(debugger.launch, {"exe": str(executable), "build": str(tmp_path)})
    breakpoints = Breakpoints()
    breakpoints.toggle("main.c", BREAK_LINE)
    states, output = [], []
    session = DebugSession(
        debug_adapters.resolve(debugger),
        tmp_path,
        None,
        launch,
        breakpoints,
        tmp_path,
        states.append,
        output.extend,
    )
    try:
        session.start()
        _wait(lambda: states and states[-1].status in ("paused", "ended"))

        assert states[-1].status == "paused", states[-1].text
        assert states[-1].text.startswith(f"Paused at main.c:{BREAK_LINE + 1}")
        assert _locals(session, states[-1].frames[0].id)["answer"] == "42"

        assert session.resume()
        _wait(lambda: states[-1].status == "ended")
        assert states[-1].text.startswith("Debug ended")
        assert "42" in output
    finally:
        session.stop()
