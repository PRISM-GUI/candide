"""The real C++ adapters: gdb and lldb-dap debugging a tiny C program, through the entries of
cpp.toml. Each is skipped where its tool is missing (gdb before 14 has no DAP)."""

import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

import pytest

from candide.core import debug_adapters
from candide.core.breakpoints import Breakpoints
from candide.core.debugger import MOST_LISTED, Debugger
from candide.core.exception_filters import ExceptionFilters
from candide.core.languages import Languages
from candide.core.thread_waits import circle
from candide.dap.session import DebugSession
from conftest import PROGRAM

MAIN = f"main{PROGRAM}"
WITH_ITS_LIBRARIES = ["-static"] if os.name == "nt" else []  # else those of another compiler may be found first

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
    executable = folder / MAIN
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


def _session(tmp_path, name, launch, breakpoints, states, **more):
    debugger = next(each for each in Languages.load_builtin().get("cpp").debuggers if each.name == name)
    return DebugSession(debug_adapters.resolve(debugger), tmp_path, None, launch(debugger), breakpoints, tmp_path, states.append, lambda _lines: None, helper=debugger.helper, **more)


ASKING = """#include <stdio.h>
#include <unistd.h>
int main(int argc, char** argv) {
    int stop = argc > 1;
    while (stop) {
        usleep(20000);
        stop += 1;
    }
    printf("terminal %d\\n", isatty(0));
    fflush(stdout);
    return 0;
}
"""


@pytest.mark.skipif(not _AVAILABLE["lldb-dap"], reason="needs lldb-dap")
def test_lldb_has_the_program_in_a_terminal(tmp_path):
    (tmp_path / "main.c").write_text(ASKING)
    subprocess.run(["cc", "-g", "-O0", str(tmp_path / "main.c"), "-o", str(tmp_path / MAIN)], check=True)
    ours, theirs = os.openpty()
    started, states = [], []

    def run(argv, cwd, env):
        started.append(subprocess.Popen(argv, cwd=cwd, env={**os.environ, **env}, stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True))

    breakpoints = Breakpoints()
    breakpoints.toggle("main.c", 8)
    session = _session(tmp_path, "lldb-dap", lambda it: {**debug_adapters.fill(it.launch, {"exe": str(tmp_path / MAIN), "build": str(tmp_path)}), **it.in_terminal}, breakpoints, states, in_terminal=run)
    session.start()
    try:
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        assert states[-1].text == "Paused at main.c:9 (breakpoint)" and len(started) == 1
        session.resume()
        _wait(lambda: states[-1].status == "ended")
        assert b"terminal 1" in os.read(ours, 4096)
        assert states[-1].text == "Debug ended (code 0)"
    finally:
        session.stop()
        for each in started:
            each.kill()
            each.wait()
        os.close(ours)
        os.close(theirs)


@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
def test_a_program_that_runs_is_joined_and_left(tmp_path, name):
    if not _AVAILABLE[name]:
        pytest.skip(f"{name} (with DAP) or cc is not installed, or ptrace is not permitted")
    (tmp_path / "main.c").write_text(ASKING)
    subprocess.run(["cc", "-g", "-O0", str(tmp_path / "main.c"), "-o", str(tmp_path / MAIN)], check=True)
    program = subprocess.Popen([tmp_path / MAIN, "on"], stdout=subprocess.DEVNULL)
    breakpoints, states = Breakpoints(), []
    breakpoints.toggle("main.c", 6)
    session = _session(tmp_path, name, lambda it: {"request": "attach", **{key: program.pid for key in it.attach}}, breakpoints, states)
    try:
        session.start()

        def is_there():
            if states and states[-1].status == "paused" and "main.c:7" not in states[-1].text:
                session.resume()
                time.sleep(0.2)
            return states and (states[-1].status == "ended" or "main.c:7" in states[-1].text)

        _wait(is_there)
        assert states[-1].text == "Paused at main.c:7 (breakpoint)"
        assert int(session.evaluate("stop", states[-1].frames[0].id, "watch").result(30).value) >= 1
        session.stop()
        time.sleep(0.3)
        assert program.poll() is None  # it goes on
    finally:
        session.stop()
        program.kill()
        program.wait()


FAILING = """#include <stdexcept>
int read(int* place) { return *place; }
double half(int count) { if (count == 0) throw std::runtime_error("no count"); return 10.0 / count; }
int main(int argc, char** argv) {
    if (argc > 1) return read(nullptr);
    return half(0);
}
"""


@pytest.mark.parametrize("arguments, where, said", [(["x"], "main.cpp:2", "SIGSEGV"), ([], "main.cpp:3", "SIGABRT, it ended itself")])
@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
def test_a_failure_is_said_with_the_line_of_the_project(tmp_path, name, arguments, where, said):
    if not _AVAILABLE[name] or shutil.which("c++") is None:
        pytest.skip(f"{name} (with DAP) or c++ is not installed, or ptrace is not permitted")
    (tmp_path / "main.cpp").write_text(FAILING)
    subprocess.run(["c++", *WITH_ITS_LIBRARIES, "-g", "-O0", str(tmp_path / "main.cpp"), "-o", str(tmp_path / MAIN)], check=True)
    states, filters = [], ExceptionFilters()
    session = _session(
        tmp_path, name, lambda it: {**debug_adapters.fill(it.launch, {"exe": str(tmp_path / MAIN), "build": str(tmp_path)}), "args": arguments},
        Breakpoints(), states, exception_filters=filters,
    )
    session.start()
    try:
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        state = states[-1]
        assert state.text.startswith(f"Paused at {where} (") and state.exception.startswith(said)
        assert state.shown.path == "main.cpp" and (state.first > 0) == (not arguments)
        assert filters.offered() and not [each for each in filters.offered() if each.label.startswith("Ada")]
    finally:
        session.stop()


NUMBERS = """#include <stdio.h>
#include <array>
#include <vector>
struct Run { double speed; int count; };
int main() {
    std::vector<double> speeds(100000, 1.5);
    std::vector<Run> runs{{400.5, 3}, {500.5, 4}};
    int grid[2][3] = {{1, 2, 3}, {4, 5, 6}};
    std::array<int, 2> pair{7, 8};
    int one = speeds.size() + pair[0] - 7;
    printf("%d %zu %d\\n", one, runs.size(), grid[1][2]);
    return 0;
}
"""


@pytest.mark.skipif(not _AVAILABLE["gdb"], reason="needs gdb")
def test_gdb_changes_nothing_for_a_value_that_is_only_read(tmp_path, monkeypatch):
    executable = _built(tmp_path)
    breakpoints, states = Breakpoints(), []
    breakpoints.toggle("main.c", BREAK_LINE)
    session = _session(tmp_path, "gdb", lambda it: debug_adapters.fill(it.launch, {"exe": str(executable), "build": str(tmp_path)}), breakpoints, states, reads_only=True)
    session.start()
    try:
        _wait(lambda: states and states[-1].status == "paused")
        frame = states[-1].frames[0].id
        with pytest.raises(ValueError):
            session.write_value("answer = 7", frame, tmp_path / "out.csv")
        monkeypatch.setattr("candide.dap.session.only_reads", lambda _expression: True)  # were it to miss one, gdb refuses
        for changes in ("answer = 7", *([] if os.name == "nt" else ["(int)getpid()"])):  # a C program there has no such function
            with pytest.raises(ValueError, match="not permitted|not allowed|disabled|may-"):
                session.write_value(changes, frame, tmp_path / "out.csv")
        assert session.evaluate("answer", frame, "watch").result(30).value == "42"
    finally:
        session.stop()


@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
def test_values_of_cpp_are_written_as_tables(tmp_path, name):
    if not _AVAILABLE[name] or shutil.which("c++") is None:
        pytest.skip(f"{name} (with DAP) or c++ is not installed, or ptrace is not permitted")
    (tmp_path / "main.cpp").write_text(NUMBERS)
    subprocess.run(["c++", *WITH_ITS_LIBRARIES, "-g", "-O0", str(tmp_path / "main.cpp"), "-o", str(tmp_path / MAIN)], check=True)
    debugger = next(each for each in Languages.load_builtin().get("cpp").debuggers if each.name == name)
    launch = debug_adapters.fill(debugger.launch, {"exe": str(tmp_path / MAIN), "build": str(tmp_path)})
    breakpoints = Breakpoints()
    breakpoints.toggle("main.cpp", 10)
    states = []
    session = DebugSession(debug_adapters.resolve(debugger), tmp_path, None, launch, breakpoints, tmp_path, states.append, lambda _lines: None, helper=debugger.helper)
    session.start()
    try:
        _wait(lambda: states and states[-1].status == "paused")
        frame, out = states[-1].frames[0].id, tmp_path / "out.csv"

        def rows(expression):
            session.write_value(expression, frame, out)
            return out.read_text().splitlines()

        assert rows("runs") == ["speed,count", "400.5,3", "500.5,4"]
        assert rows("grid") == ["column 0,column 1,column 2", "1,2,3", "4,5,6"]
        assert rows("pair") == ["value", "7", "8"]
        assert len(rows("speeds")) == 100001 and rows("speeds")[1] == "1.5"
        with pytest.raises(ValueError, match="one|no list"):
            session.write_value("one", frame, out)
        with pytest.raises(Exception, match="nothere"):
            session.write_value("nothere", frame, out)
        speeds = next(each for scope in session.scopes(frame).result(30) for each in session.variables(scope.ref).result(30) if each.name == "speeds")
        assert len(session.variables(speeds.ref).result(30)) == MOST_LISTED
    finally:
        session.stop()


SECTIONS = """\
program main
  real :: a(6) = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
  call show(a(::2))
  call show(a)
contains
  subroutine show(x)
    real, intent(in) :: x(:)
    print *, x
  end subroutine
end program
"""


def test_a_part_of_an_array_of_fortran_is_its_own_values(tmp_path):
    if not _AVAILABLE["gdb"] or shutil.which("gfortran") is None:
        pytest.skip("gdb (with DAP) or gfortran is not installed, or ptrace is not permitted")
    (tmp_path / "main.f90").write_text(SECTIONS)
    subprocess.run(["gfortran", *WITH_ITS_LIBRARIES, "-g", "-O0", str(tmp_path / "main.f90"), "-o", str(tmp_path / MAIN)], check=True)
    breakpoints, states = Breakpoints(), []
    breakpoints.toggle("main.f90", 7)
    session = _session(tmp_path, "gdb", lambda it: debug_adapters.fill(it.launch, {"exe": str(tmp_path / MAIN), "build": str(tmp_path)}), breakpoints, states)
    session.start()
    out, seen = tmp_path / "out.csv", []
    try:
        for stop in (1, 2):
            _wait(lambda: len([state for state in states if state.status == "paused"]) >= stop and states[-1].status == "paused")
            session.write_value("x", states[-1].frames[0].id, out)
            seen.append(out.read_text().split()[1:])
            if stop == 1:
                session.resume(states[-1].thread)
    finally:
        session.stop()
    assert seen == [["1.0", "3.0", "5.0"], ["1.0", "2.0", "3.0", "4.0", "5.0", "6.0"]]


CHANGING = """#include <stdlib.h>
struct item { int id; char name[8]; };
static int total;
static void touch(struct item *it) {
    it->id += 1;
    total += it->id;
}
int main(int argc, char **argv) {
    struct item one = {1, "first"};
    char *text = malloc(16);
    text[0] = 'h'; text[1] = 'i'; text[2] = 0;
    touch(&one);
    if (argc > 1) { struct item *none = 0; none->id = 3; }
    return total;
}
"""


def _changing(folder):
    (folder / "main.c").write_text(CHANGING, encoding="utf-8")
    subprocess.run(["cc", "-g", "-O0", "main.c", "-o", MAIN], cwd=folder, check=True)
    return folder / MAIN


@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
def test_a_program_stops_as_a_value_changes_and_its_bytes_are_read(tmp_path, name):
    if not _AVAILABLE[name]:
        pytest.skip(f"{name} is not there, or cannot stop a program")
    executable, states, breakpoints = _changing(tmp_path), [], Breakpoints()
    breakpoints.toggle("main.c", 11)
    session = _session(tmp_path, name, lambda each: debug_adapters.fill(each.launch, {"exe": str(executable), "build": str(tmp_path)}), breakpoints, states)
    try:
        session.start()
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        frame = states[-1].frames[0].id
        assert session.memory("text", 0, frame).result(30).data.startswith(b"hi\0")
        one = session.memory("one", 0, frame).result(30)
        assert one.size == 12 and one.data.startswith(b"\1\0\0\0first\0")
        for value in ("one.id", "total"):
            session.stop_on_change(value, True, frame).result(30)
        assert session.watched == ("one.id", "total")
        session.resume()
        _wait(lambda: states[-1].changed)
        assert states[-1].changed == "one.id: 1 \u2192 2" and states[-1].text.startswith("Paused at main.c:6: one.id")
        session.resume()
        _wait(lambda: states[-1].changed.startswith("total"))
        assert states[-1].changed == "total: 0 \u2192 2"
    finally:
        session.stop()


@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
@pytest.mark.skipif(os.name == "nt", reason="gdb writes no core file on Windows")
def test_what_is_left_of_a_crash_is_shown_and_does_not_run(tmp_path, name):
    if not _AVAILABLE[name] or not _AVAILABLE["gdb"]:
        pytest.skip(f"{name}, or gdb which writes the file, is not there")
    executable, states = _changing(tmp_path), []
    subprocess.run(["gdb", "-q", "-batch", "-ex", "run x", "-ex", "gcore core.1", str(executable)], cwd=tmp_path, check=True, capture_output=True)
    session = _session(tmp_path, name, lambda _each: {"request": "attach", "coreFile": str(tmp_path / "core.1")}, Breakpoints(), states)
    try:
        session.start()
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        assert states[-1].text.startswith("Crashed at main.c:13: ") and "SIGSEGV" in states[-1].exception, states[-1].text
        assert _locals(session, states[-1].shown.id)["argc"] == "2"
        assert session.resume()
        _wait(lambda: "nothing runs again" in states[-1].text)
        assert states[-1].status == "paused"
    finally:
        session.stop()


STEPPED = """int twice(int n) {
  return n * 2;
}
int main(int argc, char**) {
  int a = twice(argc);
  return a - 2;
}
"""


@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
def test_a_program_goes_on_by_one_instruction_and_shows_those_around(tmp_path, name):
    if not _AVAILABLE[name]:
        pytest.skip(f"needs {name}")
    (tmp_path / "main.cpp").write_text(STEPPED)
    subprocess.run(["g++", "-g", "-O0", "-o", "prog", "main.cpp"], cwd=tmp_path, check=True)
    breakpoints = Breakpoints()
    breakpoints.toggle("main.cpp", 4)
    states = []
    session = _session(tmp_path, name, lambda each: debug_adapters.fill(each.launch, {"exe": str(tmp_path / "prog"), "build": str(tmp_path)}), breakpoints, states)

    def moved(by) -> int:
        before = len([each for each in states if each.status == "paused"])
        assert by()
        _wait(lambda: len([each for each in states if each.status == "paused"]) > before)
        return int(states[-1].frames[0].instruction_pointer, 16)

    try:
        session.start()
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        assert session.steps_by_instruction and session.has_instructions
        frame = states[-1].frames[0]
        around = session.instructions(frame, 3, 12).result(30)
        here = [each.here for each in around].index(True)
        assert here == 3 and around[here].address == int(frame.instruction_pointer, 16)
        assert around[here].path == "main.cpp" and around[here].line == 5
        assert [each.address for each in around] == sorted({each.address for each in around})
        call = next(at for at, each in enumerate(around) if at >= here and "call" in each.text)
        for each in around[here + 1 : call + 1]:
            assert moved(lambda: session.step_over(by_instruction=True)) == each.address
        assert moved(lambda: session.step_into(by_instruction=True)) != around[call + 1].address
        assert states[-1].frames[0].name.startswith("twice")
    finally:
        session.stop()


DEADLOCK = """\
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <pthread.h>
#include <shared_mutex>
#include <thread>
struct Bank { std::mutex vault; };
std::mutex accounts, journal;
std::recursive_mutex deep;
std::shared_mutex table;
pthread_mutex_t plain = PTHREAD_MUTEX_INITIALIZER;
std::condition_variable ready;
void nap(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }
void pay() {
    std::lock_guard a{accounts};
    nap(50);
    std::lock_guard b{journal};
}
void audit() {
    std::scoped_lock a{journal};
    nap(50);
    std::unique_lock<std::mutex> b{accounts};
}
void digs() { std::lock_guard a{deep}; }
void reads() { std::shared_lock a{table}; }
void plainly() {
    pthread_mutex_lock(&plain);
    nap(1);
}
void waits() { std::mutex m; std::unique_lock l{m}; ready.wait(l); }
void takes() { accounts.lock(); nap(1); }
void opens(Bank* bank) { std::lock_guard a{bank->vault}; }
int main() {
    auto* bank = new Bank;
    std::lock_guard a{deep}; std::unique_lock t{table}; std::lock_guard v{bank->vault};
    pthread_mutex_lock(&plain);
    std::thread all[]{std::thread{pay}, std::thread{audit}, std::thread{digs}, std::thread{reads}, std::thread{plainly},
                      std::thread{waits}, std::thread{opens, bank}};
    nap(200);
    std::thread last{takes};
    all[0].join();
}
"""


@pytest.mark.skipif(sys.platform != "linux", reason="the lock says who has it on Linux only")
@pytest.mark.parametrize("level", ["-O0", "-O2"])
@pytest.mark.parametrize("name", ["gdb", "lldb-dap"])
@pytest.mark.parametrize("library", ["libstdc++", "libc++"])
def test_what_the_threads_wait_for_is_said(tmp_path, library, name, level):
    if not _AVAILABLE[name] or shutil.which("c++") is None:
        pytest.skip(f"{name} or c++ is not there, or ptrace is not permitted")
    (tmp_path / "main.cpp").write_text(DEADLOCK)
    executable = tmp_path / MAIN
    compiler = ["c++"] if library == "libstdc++" else ["clang++", "-stdlib=libc++"]
    if shutil.which(compiler[0]) is None or subprocess.run([*compiler, "-std=c++17", "-g", level, "-pthread", "main.cpp", "-o", MAIN], cwd=tmp_path).returncode:
        pytest.skip(f"needs {library}")
    states = []
    launch = {"exe": str(executable), "build": str(tmp_path)}
    session = _session(tmp_path, name, lambda debugger: debug_adapters.fill(debugger.launch, launch), Breakpoints(), states)
    debugger = Debugger()
    try:
        session.start()
        _wait(lambda: states and states[-1].status == "running")
        time.sleep(1.5)
        session.pause()
        _wait(lambda: states[-1].status == "paused")
        debugger.source, debugger.state = session, states[-1]
        started = time.monotonic()
        waits = debugger.waits().result(30)
        print(f"{time.monotonic() - started:.2f} s")
        main, holder = min(thread.id for thread in states[-1].threads), {wait.thread: wait.holder for wait in waits}
        vault = "" if (library, name, level) == ("libc++", "lldb-dap", "-O2") else "main"  # what leads to it is optimised out
        said = sorted((wait.of, wait.name, "main" if wait.holder == main else "another" if wait.holder else "") for wait in waits)
        assert said == sorted([
            ("end", "", ""), ("lock", "", vault), ("lock", "accounts", "another"), ("lock", "accounts", "another"), ("lock", "deep", "main"), ("lock", "journal", "another"),
            ("lock", "plain", "main"), ("lock", "table", "main" if library == "libstdc++" else ""), ("notification", "", ""),
        ])  # fmt: skip
        assert len(circle(waits)) == 2 and all(holder[each] != main for each in circle(waits))
    finally:
        session.stop()
