import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

from conftest import write_program

from candide.core import perf, processes
from candide.core.core import open_workspace
from candide.plugins import profiling
from candide.plugins.build_model import BuildModel, Target, Test
from candide.plugins.meson_jobs import RunResult

BUSY = "import time\ndef busy(seconds):\n    end = time.perf_counter() + seconds\n    while time.perf_counter() < end: pass\n"
SAMPLES = "prog 7 \n\t  401136 app::fill(int) (/b/prog)\n\t  401190 main (/b/prog)\n\nprog 7 \n\t  401190 main (/b/prog)\n\n"
FAKE_PERF = f"""\
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
said = sys.argv[1:]
with open(here / "asked.txt", "a") as asked:
    asked.write(json.dumps(said) + "\\n")
if said[0] == "script":
    print({SAMPLES!r})
elif (here / "refused").exists():
    print("Error:\\nConsider adjusting /proc/sys/kernel/perf_event_paranoid setting")
    sys.exit(255)
else:
    pathlib.Path(said[said.index("-o") + 1]).write_text("data")
    sys.exit(subprocess.call(said[said.index("--") + 1:]))
"""


@pytest.fixture
def core(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    core = open_workspace(root)
    yield core
    core.close()


def _write(core, name, text):
    (core.workspace.root / name).write_text(text, encoding="utf-8")


def _kept(core):
    return sorted(path.name for path in (core.persist_dir / "profiles").iterdir())


def test_a_python_file_is_run_and_its_hottest_functions_are_said(core):
    _write(core, "a.py", BUSY + "print('hello')\nbusy(0.3)\nraise SystemExit(2)\n")
    shown = []
    core.profiler.observe(lambda profile, asked: shown.append((profile.title, asked)))
    assert core.commands.run("run.hottest") == profiling.NOTHING
    answer = core.commands.run("run.profile_file", path="a.py")
    assert answer.startswith("exited with code 2. Profiled: ") and shown == [("a.py", False)]
    said = core.commands.run("run.hottest", limit=1).splitlines()
    assert len(said) == 4 and said[1].endswith(": busy, a.py:2") and ": a.py:4  while time" in said[3]
    start, lines, summary = core.output.last("run")
    assert (list(lines), summary) == (["hello"], "exited with code 2")
    assert not (core.workspace.root / "out.folded").exists() and len(_kept(core)) == 1


def test_a_file_that_imports_from_its_own_package_is_profiled(core):
    (core.workspace.root / "src/pkg").mkdir(parents=True)
    _write(core, "src/pkg/__init__.py", BUSY)
    _write(core, "src/pkg/app.py", "import multiprocessing\nfrom . import busy\n\nif __name__ == '__main__':\n    busy(0.3)\n"
           "    child = multiprocessing.get_context('spawn').Process(target=busy, args=(0.1,))\n    child.start()\n    child.join()\n    raise SystemExit(child.exitcode)\n")
    assert core.commands.run("run.profile_file", path="src/pkg/app.py").startswith("exited with code 0. Profiled: ")
    assert ": busy, src/pkg/__init__.py:2" in core.commands.run("run.hottest", limit=1)


def test_the_processes_a_file_starts_count_too(core):
    code = "import subprocess, sys\n" + BUSY + "if sys.argv[1:]:\n    busy(0.4)\nelse:\n    subprocess.run([sys.executable, __file__, 'child'])\n"
    _write(core, "a.py", code)
    core.commands.run("run.profile_file", path="a.py")
    assert "with 1 process it started, whose times add up" in core.profiler.latest.note
    assert any(stack[0] == "1 process it started" and "busy" in stack for stack, _ in core.profiler.latest.stacks)
    assert len(_kept(core)) == 1


def test_run_again_profiles_again_and_run_file_does_not(core):
    _write(core, "a.py", BUSY + "busy(0.1)\n")
    shown = []
    core.profiler.observe(lambda profile, _asked: shown.append(profile))
    core.commands.run("run.profile_file", path="a.py")
    assert core.commands.run("run.again").startswith("exited with code 0. Profiled")
    assert len(shown) == 2
    core.commands.run("run.file", path="a.py")
    assert core.commands.run("run.again") == "exited with code 0" and len(shown) == 2


def test_stop_ends_the_program_and_shows_where_its_time_went(core):
    _write(core, "a.py", BUSY + "print('there', flush=True)\nbusy(60)\n")
    there = threading.Event()
    core.output.observe(lambda event: there.set() if event.kind == "lines" else None)
    answers = []
    work = threading.Thread(target=lambda: answers.append(core.commands.run("run.profile_file", path="a.py")))
    work.start()
    assert there.wait(20)
    time.sleep(1.5)  # on Windows it is ended at once: what was written meanwhile stays
    assert core.commands.run("run.stop") == "stopped"
    work.join(20)
    assert answers[0].startswith("stopped. Profiled: ")
    assert "busy, a.py:2" in core.commands.run("run.hottest", limit=2)


def test_a_test_is_profiled_without_what_pytest_does_round_it(core):
    _write(core, "test_a.py", BUSY + "def test_slow():\n    busy(0.15)\n\n\ndef test_other():\n    raise SystemExit('not run')\n")
    said = core.commands.run("run.profile_test", id="test_a.py::test_slow")
    assert "exited with code 0" in said and "Profiled" in said
    busy = max((stack for stack, _time in core.profiler.latest.stacks if "busy" in stack), key=len)
    assert busy[-3:] == ("pytest", "test_slow", "busy") and busy.count("pytest") == 1
    with pytest.raises(ValueError):
        core.commands.run("run.profile_test", id="--co")


def test_pytests_frames_become_one():
    own = "x (/v/site-packages/_pytest/main.py:3);y (C:\\v\\site-packages\\pluggy\\_callers.py:9)"
    text = f"MainThread;{own};test_a (test_a.py:1);b (pytest/x.py:2) 12\nMainThread;{own} 3"
    assert profiling.without_pytest(text) == "MainThread;pytest;test_a (test_a.py:1);b (pytest/x.py:2) 12\nMainThread;pytest 3"
    lines = "# line test_a.py:2 12\n# line /v/pytest_reporter/reporter.py:3 3"
    assert profiling.without_pytest(f"MainThread;{own} 3\n{lines}") == "MainThread;pytest 3\n# line test_a.py:2 12"


def test_what_cannot_be_profiled_is_said(core, monkeypatch):
    _write(core, "a.txt", "")
    assert core.commands.run("run.profile_file", path="a.txt") == "No way to profile .txt files"
    _write(core, "b.py", "# /// script\n# dependencies = ['rich']\n# ///\n")
    monkeypatch.setattr(profiling, "script_python", lambda path, root: None)
    assert "run it once" in core.commands.run("run.profile_file", path="b.py")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert core.commands.run("run.profile_target", target="x") == "Compiled programs are profiled on Linux only"


def test_only_the_last_profiles_are_kept(core, monkeypatch):
    monkeypatch.setattr(profiling, "_KEPT", 2)
    _write(core, "a.py", BUSY + "busy(0.3)\n")
    for _ in range(4):
        core.commands.run("run.profile_file", path="a.py")
    assert len(_kept(core)) == 2


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs rights there")
def test_a_link_the_project_brought_is_not_followed(core, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (core.persist_dir / "profiles").symlink_to(outside)
    _write(core, "a.py", BUSY + "busy(0.05)\n")
    assert "Profiled" in core.commands.run("run.profile_file", path="a.py")
    assert list(outside.iterdir()) == []


def test_a_folded_file_of_the_project_is_opened(core, tmp_path):
    shown = []
    core.profiler.observe(lambda profile, asked: shown.append((profile.title, profile.unit, asked)))
    _write(core, "x.folded", "main;load 3\nmain 1\n")
    assert core.commands.run("run.open_profile", path="x.folded") == "2 functions"
    assert shown == [("x.folded", "samples", True)]
    assert core.commands.run("run.hottest", limit=1).splitlines()[1] == "3 samples own (75%), 3 samples with what it calls (75%): load"
    _write(core, "y.folded", "nothing\n")
    (tmp_path / "z.folded").write_text("a 1\n")
    for path, why in (("y.folded", "no line such as"), ("../z.folded", "not in the project")):
        with pytest.raises(profiling.ProfileError, match=why):
            core.commands.run("run.open_profile", path=path)


def test_a_recording_in_chromes_format_is_opened(core):
    draw = {"ph": "X", "pid": 1, "tid": 1, "name": "draw", "ts": 0, "dur": 2500}
    _write(core, "t.json", json.dumps({"traceEvents": [draw]}))
    assert core.commands.run("run.open_profile", path="t.json") == "1 functions"
    assert core.profiler.latest.unit == "s" and core.profiler.latest.total == pytest.approx(0.0025)
    _write(core, "package.json", '{"name": "x"}')
    with pytest.raises(profiling.ProfileError, match="package.json is no profile: it has no traceEvents"):
        core.commands.run("run.open_profile", path="package.json")


def test_where_the_compilers_time_goes(core, monkeypatch):
    class Compiled:
        def times(self, path, run):
            assert run == core.programs.aside
            header = {"pid": 1, "tid": 1, "cat": "Source", "name": "Source"}
            events = [{**header, "ph": "b", "ts": 0, "args": {"detail": "/usr/include/vector"}}, {**header, "ph": "e", "ts": 5e5}]
            return json.dumps({"traceEvents": events}).encode(), "clang++ -O2"

        def demangled(self, text):
            return text

    monkeypatch.setattr(core, "assembler", Compiled())
    assert core.commands.run("run.profile_compiling", path="a.cpp") == "Compiled in 500.0 ms, 1 steps, headers and templates"
    assert core.profiler.latest.note == "clang++ -O2" and core.profiler.latest.rows[0].function.path == "/usr/include/vector"
    monkeypatch.setattr(core, "assembler", None)
    assert core.commands.run("run.profile_compiling", path="a.cpp") == "No way to compile C++ here"


def test_agents_must_ask_to_run_and_not_to_read(core):
    asks = {info.name: info.mutating for info in core.commands.list() if info.name.startswith("run.")}
    assert asks["run.profile_file"] and asks["run.profile_target"] and asks["run.profile_compiling"] and not asks["run.hottest"] and not asks["run.open_profile"]


@pytest.fixture
def target(core, tmp_path, monkeypatch):
    """A project with the target "prog" and a fake perf; gives perf's folder."""
    if sys.platform != "linux":
        pytest.skip("perf is Linux's")
    tools, build = tmp_path / "tools", core.workspace.root / "build"
    tools.mkdir()
    build.mkdir()
    write_program(tools, "perf", FAKE_PERF)
    write_program(build, "prog", "print('from the program')\nraise SystemExit(3)\n")
    monkeypatch.setattr(profiling, "find", lambda name, outside: str(tools / name))
    core.commands.command("meson.model")(lambda: BuildModel(build, targets=(Target("prog", "executable", "id", ("prog",)),)))
    core.commands.command("meson.build_target")(lambda target: RunResult("meson compile", 0, False, 0.1))
    return tools


def test_a_target_is_built_run_with_perf_and_read(core, target):
    assert core.commands.run("run.profile_target", target="prog") == "exited with code 3. Profiled: 2.0 ms, 2 functions"
    _, lines, _ = core.output.last("run")
    assert list(lines) == ["from the program"]
    record, stat, script = map(json.loads, (target / "asked.txt").read_text().splitlines())
    assert record[:5] == ["record", "-F", "999", "--call-graph", "dwarf"]
    assert record[-2:] == ["--", str(core.workspace.root / "build" / "prog")] and stat[0] == "stat" and script[0] == "script"
    assert core.profiler.latest.rows[0].label in ("app::fill", "main")
    assert [name.rpartition(".")[2] for name in _kept(core)] == ["folded"]  # perf's own file is large
    core.commands.run("run.profile_target", target="prog")
    assert "prog: 2.0 ms in all, as before" in core.commands.run("run.hottest")


def test_a_test_of_the_build_is_profiled_as_the_build_tool_runs_it(core, target):
    build = core.workspace.root / "build"
    test = Test("quick", command=(str(build / "prog"), "--fast"), folder=str(target))
    model = BuildModel(build, targets=(Target("prog", "executable", "id", ("prog",)),), tests=(test,))
    del core.commands._commands["meson.model"]
    core.commands.command("meson.model")(lambda: model)
    assert "Profiled" in core.commands.run("run.profile_build_test", name="quick")
    assert core.profiler.latest.title == "quick"
    recorded = json.loads((target / "asked.txt").read_text().splitlines()[0])
    assert recorded[-2:] == [str(build / "prog"), "--fast"]


def test_the_threads_of_a_program_are_watched_while_perf_runs_it(core, target):
    build = core.workspace.root / "build"
    sleeping = "import threading, time\nthreading.Thread(target=time.sleep, args=(0.6,)).start()\ntime.sleep(0.6)\nraise SystemExit(0)\n"
    write_program(build, "prog", sleeping)
    assert core.commands.run("run.profile_target", target="prog") == "exited with code 0. Profiled: 2.0 ms, 2 functions"
    threads = core.profiler.latest.threads
    assert threads and sum(each.waited for each in threads) > 0.2
    assert "waited " in core.commands.run("run.hottest")


def test_the_lines_of_the_project_are_told_with_what_they_call_elsewhere(core):
    _write(core, "a.py", BUSY + "import subprocess, sys\ndef waits():\n    subprocess.run([sys.executable, '-c', 'import time; time.sleep(0.4)'])\nbusy(0.2)\nwaits()\n")
    core.commands.run("run.profile_file", path="a.py")
    lines = {each.line: each.own for each in core.profiler.latest.lines}
    assert {each.path for each in core.profiler.latest.lines} == {str(core.workspace.root / "a.py")}
    assert lines[7] > 0.3 > lines[4] > 0.05 and max(lines) <= 9  # the wait is inside the standard library
    assert "By line of the project" in (said := core.commands.run("run.hottest")) and "a.py:7" in said


_HOT = """\
#include <algorithm>
#include <cmath>
#include <vector>
static double weigh(const std::vector<double>& v, int k) {
    double sum = 0;
    for (std::size_t i = 0; i < v.size(); ++i)
        sum += std::sqrt(v[i] * k);
    return sum;
}
int main() {
    std::vector<double> v(100000, 2.0);
    double total = 0;
    for (int k = 0; k < 4000; ++k)
        total += weigh(v, k);
    return total < 0;
}
"""


@pytest.mark.skipif(not all(map(shutil.which, ("perf", "g++", "addr2line"))), reason="needs perf, GCC and binutils")
def test_the_real_perf_says_the_lines_of_a_compiled_program(core):
    root = core.workspace.root
    _write(core, "hot.cpp", _HOT)
    (root / "build").mkdir()
    subprocess.run(["g++", "-g", "-O2", "../hot.cpp", "-o", "prog"], cwd=root / "build", check=True)
    core.commands.command("meson.model")(lambda: BuildModel(root / "build", targets=(Target("prog", "executable", "id", ("prog",)),)))
    core.commands.command("meson.build_target")(lambda target: RunResult("meson compile", 0, False, 0.1))
    answer = core.commands.run("run.profile_target", target="prog")
    if "Profiled" not in answer:
        pytest.skip(answer)
    lines = core.profiler.latest.lines
    assert {each.path for each in lines} == {str(root / "hot.cpp")}
    assert sum(each.own for each in lines if each.line in (6, 7)) > 0.7 * core.profiler.latest.total


def test_a_perf_that_knows_no_offsets_is_asked_without(core, target):
    text = (target / "perf").read_text()
    (target / "perf").write_text(text.replace('if said[0] == "script":', 'if said[0] == "script" and "dsoff" in said[-1]:\n    sys.exit("Invalid field requested.")\nelif said[0] == "script":'))
    assert "2 functions" in core.commands.run("run.profile_target", target="prog") and core.profiler.latest.lines == ()


@pytest.fixture
def running(core, tmp_path, monkeypatch):
    """Starts a Python program that goes on until the test is over; gives its number."""
    monkeypatch.setattr(profiling, "_JOINED_SECONDS", 1)
    started = []

    def start(text):
        (tmp_path / "live.py").write_text(text)
        started.append(subprocess.Popen([sys.executable, str(tmp_path / "live.py")], stdout=subprocess.PIPE))
        started[-1].stdout.readline()  # it is up
        return started[-1]

    yield start
    for each in started:
        each.kill()
        each.communicate()


_LIVES = BUSY + "print('up', flush=True)\nwhile True: busy(0.01)\n"


def test_a_program_that_runs_is_profiled_with_perf_and_goes_on(core, target, running, monkeypatch):
    program = running(_LIVES)
    monkeypatch.setattr(processes.Running, "is_python", False)
    assert core.commands.run("run.profile_running", pid=program.pid) == "Profiled for 1 seconds: 2 functions. The program goes on"
    record = json.loads((target / "asked.txt").read_text().splitlines()[0])
    assert record[-5:] == ["-p", str(program.pid), "--", "sleep", "1"] and program.poll() is None
    assert core.profiler.latest.title.endswith(f"({program.pid})")
    (target / "refused").touch()
    assert "Linux " in core.commands.run("run.profile_running", pid=program.pid)


@pytest.mark.skipif(not hasattr(sys, "remote_exec"), reason="Python joins one from 3.14 on")
def test_a_python_program_that_runs_is_profiled_from_inside(core, running):
    if why := processes.refusal():
        pytest.skip(why)
    program = running(_LIVES)
    answer = core.commands.run("run.profile_running", pid=program.pid)
    if "was not joined" in answer:
        pytest.skip(answer)
    assert answer.startswith("Profiled for 1 seconds") and program.poll() is None
    assert "busy, " in core.commands.run("run.hottest")
    assert [name.rpartition(".")[2] for name in _kept(core)] == ["folded"]


def test_an_older_python_says_it_cannot_be_joined(tmp_path):
    text = "import sys, runpy\nif hasattr(sys, 'remote_exec'): del sys.remote_exec\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n"
    done = subprocess.run([sys.executable, "-c", text, str(profiling.SAMPLER), str(tmp_path / "out"), "--join", "1", "1"], capture_output=True, text=True)
    assert done.returncode == 1 and "a profiler can join one from 3.14 on" in done.stderr and not list(tmp_path.iterdir())


def test_an_agent_profiles_only_what_was_started_from_here(core, as_agent):
    (info,) = [info for info in core.commands.list() if info.name == "run.profile_running"]
    assert info.mutating and info.always_asks is True
    assert "only the user can look into it" in as_agent(core, "run.profile_running", pid=os.getppid())
    assert "run.profile_running does it, and asks the user" in as_agent(core, "run.again")
    assert "No program of yours" in core.commands.run("run.profile_running", pid=os.getpid())


def test_an_agent_does_not_read_the_profile_of_a_program_that_is_not_ours(core, target, running, monkeypatch, as_agent):
    program = running(_LIVES)
    monkeypatch.setattr(processes.Running, "is_python", False)
    monkeypatch.setattr(processes, "is_started_here", lambda _pid: False)
    core.commands.run("run.profile_running", pid=program.pid)
    assert not (core.persist_dir / "profiles").exists()  # an agent reads the project's files
    assert "only the user sees it" in as_agent(core, "run.hottest") and "app::fill" in core.commands.run("run.hottest")
    monkeypatch.setattr(processes, "is_started_here", lambda _pid: True)
    core.commands.run("run.profile_running", pid=program.pid)
    assert "app::fill" in as_agent(core, "run.hottest")


@pytest.mark.skipif(os.name == "nt", reason="rights of files")
def test_without_a_folder_of_the_project_a_profile_is_where_nobody_else_writes(core, monkeypatch, tmp_path):
    monkeypatch.setattr(core.profiler, "_folder", lambda: None)
    monkeypatch.setattr(profiling.tempfile, "tempdir", str(tmp_path))
    assert core.profiler._new_file().parent.stat().st_mode & 0o077 == 0


def test_a_kernel_that_refuses_is_said_with_what_to_do(core, target, monkeypatch, tmp_path):
    (target / "refused").touch()
    monkeypatch.setattr(perf, "_LEVEL", tmp_path / "none")
    answer = core.commands.run("run.profile_target", target="prog")
    assert "sudo sysctl kernel.perf_event_paranoid=2" in answer and core.profiler.latest is None


def test_perf_is_never_one_of_the_project_and_set_up_tools_lists_it(core, monkeypatch):
    if sys.platform != "linux":
        pytest.skip("perf is Linux's")
    assert core.profiler._tool_checks() == []
    core.commands.command("meson.model")(lambda: None)
    write_program(core.workspace.root, "perf", "")
    monkeypatch.setenv("PATH", str(core.workspace.root))
    check, valgrind = core.profiler._tool_checks()
    assert (valgrind.title, valgrind.missing, valgrind.needed) == ("valgrind", True, False)
    assert (check.title, check.missing, check.needed) == ("perf", True, False)
    assert "Set Up Tools" in core.commands.run("run.profile_target", target="prog")


def test_a_program_is_profiled_with_the_options_kept_for_it(core, tmp_path):
    (core.workspace.root / "data").mkdir()
    _write(core, "a.py", BUSY + "import os, sys\nprint(sys.argv[1:], os.environ['MODE'], os.path.basename(os.getcwd()))\nbusy(0.1)\n")
    core.commands.run("run.set_options", program="a.py", arguments="one two", variables="MODE=x", folder="data")
    assert "Profiled" in core.commands.run("run.profile_file", path="a.py")
    assert list(core.output.last("run")[1]) == ["['one', 'two'] x data"]


def test_a_target_is_profiled_with_the_options_kept_for_it(core, target):
    core.commands.run("run.set_options", program="target:prog", arguments="one 'two three'")
    core.commands.run("run.profile_target", target="prog")
    assert core.output.last("run")[0].title.endswith("prog one two three")
