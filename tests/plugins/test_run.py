import os
import subprocess
import sys
import threading
import time

import pytest

from conftest import write_program

from candide.core.python_env import names_its_needs
from candide.core.commands import CALLER
from candide.plugins.run import python_env
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins import pytest_tests
from candide.plugins.meson_jobs import RunResult
from candide.plugins.build_model import BuildModel, Target


_opened = []


@pytest.fixture(autouse=True)
def _close_cores():
    yield
    while _opened:
        _opened.pop().close()  # its file watcher thread would live on


def _core(root):
    _opened.append(open_workspace(root))
    return _opened[-1]


def _capture(core):
    events = []
    core.output.observe(events.append)
    return events


def _shown(events):
    return [
        line
        for event in events
        for line in (
            [f"$ {event.title}"] if event.kind == "start"
            else event.lines if event.kind == "lines"
            else [event.summary]
        )
    ]


def _script(root, name, body):
    (root / name).write_text(body, encoding="utf-8")


def test_run_file_runs_the_python_file_in_the_project_root(tmp_path):
    _script(tmp_path, "hello.py", "import os\nprint('hello', os.getcwd())\n")
    core = _core(tmp_path)
    events = _capture(core)

    core.commands.run("run.file", path="hello.py")

    assert _shown(events) == [
        f"$ {sys.executable} -u hello.py",
        f"hello {core.workspace.root}",
        "exited with code 0",
    ]


def test_a_file_that_imports_from_its_own_package_runs_as_a_part_of_it(tmp_path):
    (tmp_path / "src/pkg").mkdir(parents=True)
    _script(tmp_path, "src/pkg/__init__.py", "said = 'hello'\n")
    _script(tmp_path, "src/pkg/app.py", "import sys\nfrom . import said\nprint(said, sys.argv[1:])\n")
    core = _core(tmp_path)
    events = _capture(core)
    core.commands.run("run.file", path="src/pkg/app.py", arguments="a b")
    assert _shown(events) == [f"$ {sys.executable} -u -m pkg.app a b", "hello ['a', 'b']", "exited with code 0"]


def test_a_file_that_imports_its_own_package_by_its_name_finds_it(tmp_path):
    (tmp_path / "rainfall").mkdir()
    _script(tmp_path, "rainfall/__init__.py", "said = 'drizzle'\n")
    _script(tmp_path, "rainfall/report.py", "import rainfall\nprint(rainfall.said)\n")
    core = _core(tmp_path)
    events = _capture(core)
    assert core.programs.program_of_file("rainfall/report.py").env["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path)
    core.commands.run("run.file", path="rainfall/report.py")
    assert _shown(events)[1:] == ["drizzle", "exited with code 0"]


def test_the_modules_the_build_made_come_before_the_files_own_package(tmp_path):
    (tmp_path / "rainfall").mkdir()
    (tmp_path / "build").mkdir()
    _script(tmp_path, "rainfall/__init__.py", "")
    _script(tmp_path, "rainfall/report.py", "import rainfall\n")
    core = _core(tmp_path)
    core.workspace.set_active_build(BuildFolder(tmp_path / "build", "build", None, [tmp_path / "build"]))
    assert python_env(core, "rainfall/report.py")["PYTHONPATH"].split(os.pathsep)[:2] == [str(tmp_path / "build"), str(tmp_path)]


def test_a_web_application_is_served(tmp_path):
    """Run by its path, it would end at once."""
    (tmp_path / "flask.py").write_text("import sys\nprint(sys.argv[1:])\n")
    (tmp_path / "web").mkdir()
    _script(tmp_path, "web/hello.py", "from flask import Flask\napp = Flask(__name__)\n")
    core = _core(tmp_path)
    events = _capture(core)
    core.commands.run("run.file", path="web/hello.py")
    assert _shown(events) == [f"$ {sys.executable} -u -m flask --app web/hello.py:app run --debug", "['--app', 'web/hello.py:app', 'run', '--debug']", "exited with code 0"]
    core.commands.run("run.set_options", program="web/hello.py", folder="web")
    assert core.programs.program_of_file("web/hello.py").argv[-3] == f"{tmp_path / 'web/hello.py'}:app"
    assert core.programs.program_of_file("web/hello.py", "--help").argv[-2:] == [str(tmp_path / "web/hello.py"), "--help"]  # one's own words: as it is


def test_a_non_zero_exit_shows_its_code_and_stderr_too(tmp_path):
    _script(tmp_path, "bad.py", "import sys\nprint('out', flush=True)\nprint('bad', file=sys.stderr)\nsys.exit(3)\n")
    core = _core(tmp_path)
    events = _capture(core)

    core.commands.run("run.file", path="bad.py")

    assert _shown(events)[1:] == ["out", "bad", "exited with code 3"]


_NEEDS = "# /// script\n# requires-python = \">=3.12\"\n# dependencies = [\"rich\"]\n# ///\nprint(1)\n"


def test_a_script_that_names_its_packages_runs_with_uv(tmp_path, monkeypatch):
    _script(tmp_path, "tool.py", _NEEDS)
    fake = tmp_path / "uv"
    fake.write_text('#!/bin/sh\necho "uv $@"\n')
    fake.chmod(0o755)
    monkeypatch.setattr("candide.plugins.run.uv_program", lambda: str(fake))
    core = _core(tmp_path)
    events = _capture(core)
    assert core.commands.run("run.file", path="tool.py").startswith("exit")
    assert "uv run --script tool.py" in "".join(str(event) for event in events)
    monkeypatch.setattr("candide.plugins.run.uv_program", lambda: None)
    assert "Set Up Tools" in core.commands.run("run.file", path="tool.py")


@pytest.mark.parametrize(
    "text, expected",
    [(_NEEDS, True), (_NEEDS.replace("\n", "\r\n"), True), ("#!/usr/bin/env python\n" + _NEEDS, True), ("# /// script\nprint(1)\n# ///\n", False),
     ("print('# /// script')\n", False), ("# /// script\n" + "# a\n" * 20000, False), ("# /// script\r\n" * 20000 + "# a\r\n" * 20000, False)],
)
def test_which_scripts_name_their_packages(tmp_path, text, expected):
    (tmp_path / "a.py").write_bytes(text.encode())
    assert names_its_needs(tmp_path / "a.py") is expected


def test_run_file_of_a_language_with_no_run_command_says_so(tmp_path):
    (tmp_path / "main.cpp").write_text("int main() {}\n", encoding="utf-8")
    core = _core(tmp_path)

    assert core.commands.run("run.file", path="main.cpp") == "No way to run C++ files"


def test_run_again_repeats_the_last_run(tmp_path):
    _script(tmp_path, "hello.py", "print('hi')\n")
    core = _core(tmp_path)
    events = _capture(core)

    core.commands.run("run.file", path="hello.py")
    core.commands.run("run.again")

    titles = [event.title for event in events if event.kind == "start"]
    assert titles == [f"{sys.executable} -u hello.py"] * 2


def test_run_again_with_nothing_run_says_so(tmp_path):
    core = _core(tmp_path)

    assert core.commands.run("run.again") == "Nothing to run again"


_HELLO = "hello.exe" if os.name == "nt" else "hello"  # as Meson names it


def _meson(core, build, exit_code=0, calls=None):
    model = BuildModel(build, targets=(Target("hello", "executable", "id1", (_HELLO,)),))

    def build_target(target):
        calls.append(("build", target))
        return RunResult(f"meson compile -C builddir {target}", exit_code, False, 0.1)

    core.commands.command("meson.model")(lambda: model)
    core.commands.command("meson.build_target")(build_target)


def test_run_target_builds_the_target_then_starts_its_executable_in_the_build_folder(tmp_path):
    build = tmp_path / "builddir"
    build.mkdir()
    write_program(build, "hello", "import pathlib\npathlib.Path('ran.txt').write_text('ran')\n")
    core = _core(tmp_path)
    calls = []
    _meson(core, build, calls=calls)

    core.commands.run("run.target", target="hello")

    assert calls == [("build", "hello")]
    assert (build / "ran.txt").read_text(encoding="utf-8") == "ran"


def test_a_failed_build_does_not_start_the_executable(tmp_path):
    build = tmp_path / "builddir"
    build.mkdir()
    write_program(build, "hello", "import pathlib\npathlib.Path('ran.txt').write_text('ran')\n")
    core = _core(tmp_path)
    calls = []
    _meson(core, build, exit_code=1, calls=calls)

    result = core.commands.run("run.target", target="hello")

    assert calls == [("build", "hello")]
    assert not (build / "ran.txt").exists()
    assert result == "Not started: failed (0.1 s)"


def test_stop_terminates_the_running_program_and_says_stopped(tmp_path):
    _script(tmp_path, "sleep.py", "import time\ntime.sleep(60)\n")
    core = _core(tmp_path)
    events = _capture(core)
    started = threading.Event()
    core.output.observe(lambda event: started.set() if event.kind == "start" else None)
    worker = threading.Thread(target=core.commands.run, args=("run.file",), kwargs={"path": "sleep.py"})
    worker.start()
    assert started.wait(10)

    while core.commands.run("run.stop") != "stopped":  # the program may still be starting
        time.sleep(0.05)
    worker.join(10)

    assert not worker.is_alive()
    assert _shown(events)[-1] == "stopped"


def test_a_new_run_stops_the_one_before_it(tmp_path):
    _script(tmp_path, "sleep.py", "import time\ntime.sleep(60)\n")
    _script(tmp_path, "hello.py", "print('hi')\n")
    core = _core(tmp_path)
    events = _capture(core)
    started = threading.Event()
    core.output.observe(lambda event: started.set() if event.kind == "start" else None)
    worker = threading.Thread(target=core.commands.run, args=("run.file",), kwargs={"path": "sleep.py"})
    worker.start()
    assert started.wait(10)

    core.commands.run("run.file", path="hello.py")
    worker.join(10)

    assert [event.summary for event in events if event.kind == "finish"] == [
        "stopped",
        "exited with code 0",
    ]


def _started_on_a_thread(core, name, **args):
    worker = threading.Thread(target=core.commands.run, args=(name,), kwargs=args)
    worker.start()
    return worker


def test_python_output_shows_while_the_program_still_runs(tmp_path):
    _script(tmp_path, "loop.py", "import time\nprint('listening')\ntime.sleep(60)\n")
    core = _core(tmp_path)
    seen = threading.Event()
    core.output.observe(lambda event: seen.set() if event.kind == "lines" else None)
    worker = _started_on_a_thread(core, "run.file", path="loop.py")
    try:
        assert seen.wait(10)
    finally:
        core.commands.run("run.stop")
        worker.join(10)


def test_stop_during_the_build_of_a_target_cancels_it_and_the_program_never_starts(tmp_path):
    build = tmp_path / "builddir"
    build.mkdir()
    write_program(build, "hello", "import pathlib\npathlib.Path('ran.txt').write_text('ran')\n")
    core = _core(tmp_path)
    model = BuildModel(build, targets=(Target("hello", "executable", "id1", (_HELLO,)),))
    building, cancelled = threading.Event(), threading.Event()

    def build_target(target):
        building.set()
        cancelled.wait(10)
        return RunResult("meson compile", 0, False, 0.1)

    core.commands.command("meson.model")(lambda: model)
    core.commands.command("meson.build_target")(build_target)
    core.commands.command("meson.cancel")(cancelled.set)
    results = []
    worker = threading.Thread(
        target=lambda: results.append(core.commands.run("run.target", target="hello"))
    )
    worker.start()
    assert building.wait(10)

    assert core.commands.run("run.stop") == "stopped"
    worker.join(10)

    assert results == ["stopped"]
    assert not (build / "ran.txt").exists()


def test_run_file_puts_the_build_folders_python_paths_before_the_inherited_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/inherited")
    _script(tmp_path, "show.py", "import os\nprint(os.environ['PYTHONPATH'])\n")
    core = _core(tmp_path)
    paths = [tmp_path / "builddir" / "bindings", tmp_path / "builddir" / "other"]
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", None, paths))
    events = _capture(core)

    core.commands.run("run.file", path="show.py")

    assert _shown(events)[1] == os.pathsep.join([*map(str, paths), "/inherited"])


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for a program")
def test_programs_of_the_environment_are_found_by_their_names(tmp_path):
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", tmp_path / ".venv"], check=True)
    program = tmp_path / ".venv" / "bin" / "demo-tool"
    program.write_text("#!/bin/sh\necho from the environment\n")
    program.chmod(0o755)
    Trust().trust(tmp_path)
    _script(tmp_path, "show.py", "import subprocess\nprint(subprocess.run(['demo-tool'], capture_output=True, text=True).stdout.strip())\n")
    core = _core(tmp_path)
    events = _capture(core)

    core.commands.run("run.file", path="show.py")

    assert _shown(events)[1] == "from the environment"
    assert pytest_tests._env(core, tmp_path / "report")["PATH"].startswith(str(program.parent))
    Trust().distrust(tmp_path)
    assert "PATH" not in pytest_tests._env(core, tmp_path / "report")


def test_three_quick_runs_leave_only_the_last_one_running(tmp_path):
    ignores_term = "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)\n"
    _script(tmp_path, "stubborn.py", ignores_term)
    _script(tmp_path, "last.py", "print('last')\n")
    core = _core(tmp_path)
    events = _capture(core)
    first = _started_on_a_thread(core, "run.file", path="stubborn.py")
    while not any(event.kind == "start" for event in events):
        time.sleep(0.02)
    time.sleep(0.5)  # the program has installed its SIGTERM handler

    second = _started_on_a_thread(core, "run.file", path="stubborn.py")
    time.sleep(0.3)
    third = _started_on_a_thread(core, "run.file", path="last.py")
    for worker in (first, second, third):
        worker.join(20)

    assert not any(worker.is_alive() for worker in (first, second, third))
    starts = [event.title for event in events if event.kind == "start"]
    stubborn, last = f"{sys.executable} -u stubborn.py", f"{sys.executable} -u last.py"
    # Windows ends the first at once, so the second may start before the third replaces it.
    assert starts == [stubborn, last] or (os.name == "nt" and starts == [stubborn, stubborn, last])


def test_run_file_uses_the_virtualenv_python_of_the_workspace(tmp_path):
    _script(tmp_path, "hello.py", "print('hi')\n")
    (tmp_path / "env" / "bin").mkdir(parents=True)
    (tmp_path / "env" / "pyvenv.cfg").write_text("")
    python = tmp_path / "env" / "bin" / "python"
    python.symlink_to(sys.executable)
    core = _core(tmp_path)
    events = _capture(core)

    core.commands.run("run.file", path="hello.py")

    assert _shown(events)[0] == f"$ {core.workspace.root / 'env' / 'bin' / 'python'} -u hello.py"


SAYS = "import os, sys\nprint(sys.argv[1:], os.environ.get('MODE'), os.path.basename(os.getcwd()))\n"


def test_a_file_runs_with_the_options_kept_for_it_and_run_again_with_those_of_then(tmp_path):
    _script(tmp_path, "a.py", SAYS)
    (tmp_path / "data").mkdir()
    core = _core(tmp_path)
    events = _capture(core)
    run = core.commands.run
    assert run("run.set_options", program="a.py", arguments='--n "two words"', variables="MODE=fast", folder="data") == "kept"
    assert run("run.options", program="a.py") == {
        "arguments": '--n "two words"', "variables": "MODE=fast", "folder": "data", "terminal": False
    }
    run("run.file", path="a.py")
    assert "['--n', 'two words'] fast data" in _shown(events)
    run("run.set_options", program="a.py", arguments="later")
    run("run.again")
    assert f"['later'] None {tmp_path.name}" in _shown(events)


def test_arguments_given_to_a_run_are_for_it_and_its_repeats_only(tmp_path):
    _script(tmp_path, "a.py", SAYS)
    core = _core(tmp_path)
    events = _capture(core)
    core.commands.run("run.set_options", program="a.py", arguments="kept", variables="MODE=x")
    core.commands.run("run.file", path="a.py", arguments="once")
    core.commands.run("run.again")
    core.commands.run("run.file", path="a.py")
    said = [line for line in _shown(events) if line.startswith("[")]
    assert said == [f"['once'] x {tmp_path.name}"] * 2 + [f"['kept'] x {tmp_path.name}"]


def test_options_that_cannot_be_are_refused_and_not_kept(tmp_path):
    core = _core(tmp_path)
    for wrong in ({"arguments": '"'}, {"variables": "MODE"}, {"folder": "missing"}):
        with pytest.raises(ValueError):
            core.commands.run("run.set_options", program="a.py", **wrong)
    assert core.run_options.programs() == []


def test_a_target_runs_with_the_options_kept_for_it(tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    write_program(build, "hello", SAYS)
    core = _core(tmp_path)
    _meson(core, build, calls=[])
    events = _capture(core)
    core.commands.run("run.set_options", program="target:hello", arguments="a b", folder=".")
    core.commands.run("run.target", target="hello")
    assert f"['a', 'b'] None {tmp_path.name}" in _shown(events)


def test_an_agent_reads_why_its_program_failed_and_that_again_later(tmp_path):
    _script(tmp_path, "bad.py", "for i in range(200): print('line', i)\nraise SystemExit(3)\n")
    _script(tmp_path, "good.py", "print('fine')\n")
    core = _core(tmp_path)
    assert core.commands.run("run.file", path="bad.py") == "exited with code 3"  # the user's: a line for the status bar
    before = CALLER.set(1)
    try:
        said = core.commands.run("run.file", path="bad.py")
        assert said.startswith("exited with code 3") and "> line 199" in said and "> line 100\n" not in said
        run = int(said.partition("run=")[2].partition(")")[0])
        assert core.commands.run("run.file", path="good.py") == "exited with code 0"
        again = core.commands.run("run.output", run=run, lines=150)
        assert "> line 50\n" in again and "50 lines before" in again
        listed = core.commands.run("run.output")
        assert f"{run}: " in listed and len(listed.splitlines()) == 2  # not the user's
        with pytest.raises(ValueError, match="not kept"):
            core.commands.run("run.output", run=run - 1)
    finally:
        CALLER.reset(before)
