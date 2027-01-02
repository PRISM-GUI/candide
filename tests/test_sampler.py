"""candide/sampler.py, run as Candide runs it: on its own, in a Python that knows nothing of Candide."""

import ast
import multiprocessing
import os
import pathlib
import shutil
import signal
import subprocess
import threading
import sys
import time

import pytest

import candide.sampler
from candide.core import profiles
from candide.core.profile_processes import FOLDER, with_processes

SAMPLER = candide.sampler.__file__
BUSY = """\
import time

def busy(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass
"""


def _run(folder, code, *arguments, program="a.py", **options):
    (folder / program).write_text(code, encoding="utf-8")
    command = [sys.executable, "-u", SAMPLER, str(folder / "out.folded"), program, *arguments]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=60, **options)


def _plain(folder, *arguments, program="a.py"):
    return subprocess.run([sys.executable, program, *arguments], cwd=folder, capture_output=True, text=True, timeout=60)


def _profile(folder):
    text = (folder / "out.folded").read_text(encoding="utf-8")
    return profiles.read(text, "a.py", unit="s", per_unit=1e6, threads=True)


def _row(profile, name):
    return next(row for row in profile.rows if row.function.name == name)


def test_the_time_goes_to_the_functions_that_took_it(tmp_path):
    done = _run(tmp_path, BUSY + "def long():\n    busy(0.6)\ndef short():\n    busy(0.2)\nlong()\nshort()\n")
    assert (done.returncode, done.stderr) == (0, "")
    profile = _profile(tmp_path)
    long, short = _row(profile, "long"), _row(profile, "short")
    assert long.total == pytest.approx(0.6, abs=0.15) and short.total == pytest.approx(0.2, abs=0.1)
    assert long.own < 0.1 and _row(profile, "busy").own == pytest.approx(0.8, abs=0.2)
    assert (long.function.path, long.function.line) == (str(tmp_path / "a.py"), 7)
    assert {stack[:2] for stack, seconds in profile.stacks if seconds > 0.05} == {("MainThread", "a.py")}


def test_a_c_function_that_keeps_the_others_waiting_counts_whole(tmp_path):
    code = (
        "import re, time\ndef slow():\n    re.match('(a+)+$', 'a' * 23 + 'b')\n"
        "begin = time.perf_counter()\nslow()\nprint(time.perf_counter() - begin)\n"
    )
    took = float(_run(tmp_path, code).stdout)
    assert _row(_profile(tmp_path), "slow").total == pytest.approx(took, rel=0.1, abs=0.05)


SEES_ITSELF = """\
import atexit, pickle, sys, threading
class Point: pass
def later():
    print(type(pickle.loads(pickle.dumps(Point()))).__name__, sys.modules["__main__"].__dict__ is globals())
atexit.register(later)
threading.Thread(target=lambda: (threading.main_thread().join(), later())).start()
print(__name__, __file__, sys.argv, sys.path[0], __package__, __spec__, __doc__, sorted(globals()))
"""


def test_a_program_sees_what_it_sees_without_us(tmp_path):
    sampled = _run(tmp_path, SEES_ITSELF, "x", "-y")
    assert "Point True" in sampled.stdout
    assert sampled.stdout.replace("'__builtins__', '__cached__'", "'__builtins__'") == _plain(tmp_path, "x", "-y").stdout.replace(
        "'__builtins__', '__cached__'", "'__builtins__'"
    )


@pytest.mark.parametrize(
    "last, code",
    [("raise ValueError('no')", 1), ("import sys; sys.exit(3)", 3), ("import sys; sys.exit('bad')", 1), ("raise SystemExit", 0)],
)
def test_a_program_that_ends_badly_says_the_same_and_its_time_is_kept(tmp_path, last, code):
    sampled = _run(tmp_path, f"{BUSY}busy(0.3)\n{last}\n")  # the first look may come 50 ms late
    plain = _plain(tmp_path)
    assert (sampled.returncode, sampled.stderr) == (code, plain.stderr) and plain.returncode == code
    assert _row(_profile(tmp_path), "busy").own > 0.05


def test_the_time_since_the_last_look_goes_to_what_ran_then_when_nothing_runs_any_more(tmp_path):
    """On a busy machine the next look can come after the end."""
    names = {}
    exec(compile("import time\ndef busy(look):\n    look()\n    time.sleep(0.2)\n", "a.py", "exec"), names)
    noted = candide.sampler.Sampler(tmp_path / "out.folded", inside={threading.get_ident(): names})
    names["busy"](noted._note)
    noted._note()
    time.sleep(1)  # nobody's
    noted.finish()
    assert 0.19 < _row(_profile(tmp_path), "busy").own < 1


def test_a_mistake_in_the_syntax_is_said_as_python_says_it(tmp_path):
    sampled = _run(tmp_path, "def (:\n")
    assert (sampled.returncode, sampled.stderr) == (1, _plain(tmp_path).stderr)


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a program at once")
def test_stop_keeps_what_is_known(tmp_path):
    (tmp_path / "a.py").write_text(f"{BUSY}print('there', flush=True)\nbusy(60)\n")
    command = [sys.executable, "-u", SAMPLER, str(tmp_path / "out.folded"), "a.py"]
    with subprocess.Popen(command, cwd=tmp_path, stdout=subprocess.PIPE) as program:
        assert program.stdout.readline() == b"there\n"
        time.sleep(0.4)
        program.terminate()
        assert program.wait(10) == -signal.SIGTERM
    assert _row(_profile(tmp_path), "busy").own > 0.2


def test_a_program_that_is_killed_leaves_what_was_written_before(tmp_path):
    _run(tmp_path, f"{BUSY}import os\nbusy(1.5)\nos._exit(4)\n")
    assert _row(_profile(tmp_path), "busy").own > 0.9


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork here")
def test_a_copy_of_the_program_writes_nothing(tmp_path):
    code = f"{BUSY}import os, sys\nchild = os.fork()\nif not child:\n    sys.exit()\nos.waitpid(child, 0)\nbusy(0.3)\n"
    assert _run(tmp_path, code).returncode == 0
    assert _row(_profile(tmp_path), "busy").own > 0.2


def test_each_thread_has_its_name_and_deep_stacks_are_cut(tmp_path):
    code = (
        "import sys, threading\nsys.setrecursionlimit(5000)\n"
        "def deep(left):\n    return busy(0.3) if left == 0 else deep(left - 1)\n"
        "threading.Thread(target=deep, args=(900,), name='wor;ker 1').start()\n"
    )
    _run(tmp_path, BUSY + code)
    profile = _profile(tmp_path)
    ours = [stack for stack, _ in profile.stacks if stack[0] == "wor:ker 1"]
    assert ours and max(map(len, ours)) < 210 and any("..." in stack and stack[-1] == "busy" for stack in ours)
    assert "sampler" not in {stack[0] for stack, _ in profile.stacks}


def test_a_package_runs_as_with_dash_m(tmp_path):
    package = tmp_path / "tool"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "words.py").write_text("SAID = 'said'\n")
    (package / "__main__.py").write_text("import sys\nfrom .words import SAID\nprint(SAID, sys.argv[1:], sys.path[0], __name__, __package__)\n")
    ours = subprocess.run([sys.executable, SAMPLER, tmp_path / "out", "-m", "tool", "a", "-m"], cwd=tmp_path, capture_output=True, text=True)
    theirs = subprocess.run([sys.executable, "-m", "tool", "a", "-m"], cwd=tmp_path, capture_output=True, text=True)
    assert (ours.returncode, ours.stdout, ours.stderr) == (0, theirs.stdout, "")
    gone = subprocess.run([sys.executable, SAMPLER, tmp_path / "out", "-m", "no_such_tool"], cwd=tmp_path, capture_output=True, text=True)
    assert gone.returncode == 1 and gone.stderr == "No module named no_such_tool\n"


def _others(folder, code, **variables):
    """The profile of what the program starts, one Python process or more."""
    notes = folder / "processes"
    notes.mkdir()
    done = _run(folder, code, env={**os.environ, FOLDER: str(notes), **variables})
    assert (done.returncode, done.stderr) == (0, "")
    text, _said = with_processes("", notes)
    return done, profiles.read(text, "a.py", unit="s", per_unit=1e6, threads=True)


POOL = """\
import multiprocessing as mp

def work(seconds):
    busy(seconds)

if __name__ == "__main__":
    with mp.get_context({how!r}).Pool(2) as pool:
        pool.map(work, [0.3] * 4, chunksize=1)
"""


@pytest.mark.parametrize("how", multiprocessing.get_all_start_methods())
def test_the_processes_of_a_pool_are_noted(tmp_path, how):
    _done, profile = _others(tmp_path, BUSY + POOL.format(how=how))
    work = _row(profile, "work")
    least = 0 if os.name == "nt" else 0.9  # a Pool ends its processes there at once: what they did last is not written
    assert least < work.total < 1.8 and (work.function.path, work.function.line) == (str(tmp_path / "a.py"), 9)
    assert {stack[0] for stack, _ in profile.stacks} == {"2 processes it started"}


MISSED = """
import os, signal, threading, time, warnings
warnings.simplefilter("ignore")  # of a fork beside threads

def stopped_elsewhere():
    time.sleep(0.3)
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)  # as one that comes just before the read
    time.sleep(30)

pid = os.fork()
if pid == 0:
    busy(0.3)
    if {closes}:
        os.closerange(3, 100)
    read, write = os.pipe()
    os.write(write, b"its own")
    time.sleep(0.1)
    print(os.read(read, 100), flush=True)
    threading.Thread(target=stopped_elsewhere, daemon=True).start()
    os.read(read, 1)
threading.Timer(8, lambda: os.kill(pid, signal.SIGKILL)).start()
print(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), flush=True)
os._exit(0)
"""


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
@pytest.mark.parametrize("closes", [False, True], ids=["a stop is not missed", "a file of the program is not read"])
def test_a_copy_stopped_just_before_it_waits(tmp_path, closes):
    done, profile = _others(tmp_path, BUSY + MISSED.format(closes=closes))
    assert done.stdout.splitlines()[0] == "b'its own'"
    if not closes:
        assert done.stdout.splitlines()[1] == "-15" and _row(profile, "busy").own > 0.2


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_the_sampler_s_own_file_is_at_a_number_no_other_takes():
    read, write = os.pipe()
    high = candide.sampler._out_of_the_way(read)
    others = os.pipe()
    assert high >= 200 and read in others and os.get_inheritable(high) is False
    os.write(write, b"x")
    assert os.read(high, 10) == b"x"
    for end in (high, write, *others):
        os.close(end)


MANY_POOLS = """
import multiprocessing as mp

if __name__ == "__main__":
    for _ in range(60):
        with mp.get_context("fork").Pool(4) as pool:
            pool.map(abs, range(8), chunksize=1)
"""


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
@pytest.mark.parametrize("followed", [True, False])
def test_a_pool_ended_at_once_does_not_hang(tmp_path, followed):
    (tmp_path / "processes").mkdir()
    env = {**os.environ, **({FOLDER: str(tmp_path / "processes")} if followed else {})}
    assert _run(tmp_path, MANY_POOLS, env=env).returncode == 0


def test_a_python_the_program_starts_is_noted_and_sees_little_of_it(tmp_path):
    (tmp_path / "own").mkdir()
    (tmp_path / "own" / "sitecustomize.py").write_text("import builtins\nbuiltins.hidden = 'found'\n")
    (tmp_path / "b.py").write_text(f"{BUSY}import sys\nprint(hidden, 'sampler_start' in str(sys.path), sys.argv[1:])\nbusy(0.4)\nsys.exit(3)\n")
    code = "import subprocess, sys\nprint(subprocess.run([sys.executable, 'b.py', 'x']).returncode)\n"
    done, profile = _others(tmp_path, code, PYTHONPATH=str(tmp_path / "own"))
    assert done.stdout.splitlines() == ["found False ['x']", "3"]
    assert _row(profile, "busy").function.path == str(tmp_path / "b.py") and _row(profile, "busy").own > 0.25


def test_a_thread_that_begins_or_ends_is_no_thread_without_a_name(tmp_path):
    sampler = candide.sampler.Sampler(str(tmp_path / "out"))
    begins = sampler._name(threading.Thread._bootstrap.__code__)
    sampler._add((begins, "run (threading.py:1)"), 1, 0.1)
    assert sampler._stacks == {}
    sampler._add(("work (a.py:1)",), 1, 0.1)  # of a thread the threading module does not know
    assert list(sampler._stacks) == [("thread", "work (a.py:1)")]


def test_the_oldest_python_here_runs_it(tmp_path):
    older = next(filter(None, (shutil.which(f"python3.{minor}") for minor in range(8, 12))), None)
    if older is None:
        pytest.skip("no Python older than 3.12 here")
    (tmp_path / "a.py").write_text(f"{BUSY}busy(0.3)\n")
    subprocess.run([older, SAMPLER, str(tmp_path / "out.folded"), "a.py"], cwd=tmp_path, check=True, timeout=60)
    assert _row(_profile(tmp_path), "busy").own > 0.2


def test_it_needs_nothing_but_the_standard_library_of_python_3_8():
    start = pathlib.Path(SAMPLER).parent / "sampler_start" / "sitecustomize.py"
    tree = ast.parse(pathlib.Path(SAMPLER).read_text(encoding="utf-8") + start.read_text(encoding="utf-8"), feature_version=(3, 8))
    names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert {name.partition(".")[0] for name in names} <= {*sys.stdlib_module_names, "sitecustomize"}
