"""The programs here are small, and say what Go's benchmarks say when they do."""

import subprocess
import threading

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import timing
from candide.plugins.timing import COMMAND, KEPT

COUNTS = """\
import pathlib
with pathlib.Path("runs.txt").open("a", encoding="utf-8") as file:
    file.write("a run\\n")
"""

BENCHMARK = """\
print("BenchmarkX-8  100  123 ns/op")
"""


@pytest.fixture
def core(tmp_path):
    core = open_workspace(tmp_path)
    yield core
    core.close()


def _timed(core, program="app.py", **more):
    return core.commands.run(COMMAND, program=program, **more)


def _whole(measure):
    """What the whole program took, one time for each run."""
    [whole] = [part for part in measure["parts"] if part["name"] == ""]
    return whole["seconds"]


def test_a_program_that_ends_at_once_is_run_as_often_as_asked_for_and_once_more(core, tmp_path):
    (tmp_path / "app.py").write_text(COUNTS)
    made = _timed(core, runs=6)
    assert (tmp_path / "runs.txt").read_text().splitlines() == ["a run"] * 7
    assert made["measure"]["program"] == "app.py" and len(_whole(made["measure"])) == 6


def test_its_time_is_about_as_long_as_it_sleeps(core, tmp_path):
    (tmp_path / "app.py").write_text("import time\ntime.sleep(0.2)\n")
    seconds = _whole(_timed(core, runs=5)["measure"])
    assert len(seconds) == 5 and all(0.15 <= each < 5 for each in seconds)


def test_the_benchmarks_it_prints_are_kept_and_said_after_its_own_time(core, tmp_path):
    (tmp_path / "app.py").write_text(BENCHMARK)
    made = _timed(core, runs=5)
    [benchmark] = [part for part in made["measure"]["parts"] if part["name"] == "BenchmarkX"]
    assert len(benchmark["seconds"]) == 5 and all(each > 0 for each in benchmark["seconds"])
    lines = made["said"].splitlines()
    assert len(lines) == 2 and any(line.startswith("BenchmarkX  123 ns") for line in lines)


def test_a_second_time_is_compared_with_the_one_before(core, tmp_path):
    (tmp_path / "app.py").write_text("import time\ntime.sleep(0.4)\n")
    first = _timed(core, runs=5)
    (tmp_path / "app.py").write_text("")
    second = _timed(core, runs=5)
    assert first["said"].endswith("s, 5 runs") and "faster" not in first["said"]
    assert " faster, 5 runs, beside 20" in second["said"]


def test_a_run_that_ends_with_another_code_keeps_nothing(core, tmp_path):
    (tmp_path / "app.py").write_text("import sys\nprint('Said one thing')\nsys.exit(3)\n")
    made = _timed(core, runs=5)
    assert made["measure"] is None
    assert made["said"].splitlines() == ["It ended with code 3: nothing was timed", "Said one thing"]
    assert core.commands.run(KEPT, program="app.py") == []


def test_stop_ends_it(core, tmp_path):
    (tmp_path / "app.py").write_text("import pathlib, time\npathlib.Path('began').touch()\ntime.sleep(60)\n")
    said = []
    timing_it = threading.Thread(target=lambda: said.append(_timed(core, runs=5)["said"]))
    timing_it.start()
    while not (tmp_path / "began").exists() and timing_it.is_alive():
        timing_it.join(0.02)
    core.commands.run("run.stop")
    timing_it.join(20)
    assert said == ["Stopped"]


def test_how_many_runs_is_five_to_a_thousand(core, tmp_path):
    (tmp_path / "app.py").write_text("")
    for wrong in (4, 1001):
        with pytest.raises(ValueError):
            _timed(core, runs=wrong)
    assert len(_whole(_timed(core, runs=5)["measure"])) == 5


def test_without_a_number_it_makes_five_runs_at_least_and_thirty_at_most(core, tmp_path):
    (tmp_path / "app.py").write_text("")
    assert 5 <= len(_whole(_timed(core)["measure"])) <= 30


def test_the_times_kept_are_the_newest_first(core, tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text("")
    moments = iter(["2026-01-05T14:02:01", "2026-01-05T14:02:02"])
    monkeypatch.setattr(timing, "_when", lambda: next(moments))
    first, second = _timed(core, runs=5), _timed(core, runs=5)
    kept = core.commands.run(KEPT, program="app.py")
    assert [each["when"] for each in kept] == ["2026-01-05T14:02:02", "2026-01-05T14:02:01"]
    assert kept == [second["measure"], first["measure"]]


def test_a_file_nothing_runs_says_so(core, tmp_path):
    (tmp_path / "notes.md").write_text("# Notes\n")
    made = _timed(core, "notes.md")
    assert made["measure"] is None and made["said"].startswith("No way to run")


def test_an_agent_must_ask(core):
    [info] = [info for info in core.commands.list() if info.name == COMMAND]
    [reading] = [info for info in core.commands.list() if info.name == KEPT]
    assert info.mutating and not reading.mutating


def test_the_commit_is_kept_with_the_time(tmp_path):
    def git(*words):
        subprocess.run(["git", "-c", "user.name=A", "-c", "user.email=a@example.org", *words], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "app.py").write_text("")
    git("init")
    git("add", "app.py")
    git("commit", "-m", "One")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    try:
        (tmp_path / "notes.txt").write_text("not of the commit, nor of the program")
        clean = _timed(core, runs=5)["measure"]
        (tmp_path / "app.py").write_text("1\n")
        changed = _timed(core, runs=5)
    finally:
        core.close()
    assert len(clean["commit"]) == 8 and not clean["is_changed"]
    assert changed["measure"]["commit"] == clean["commit"] and changed["measure"]["is_changed"]
    assert changed["said"].endswith(f"beside {clean['commit']}")
