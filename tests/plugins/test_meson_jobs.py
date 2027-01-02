import pathlib
import sys
import threading
import time

import pytest

from candide.core.output import Output
from candide.plugins.meson_jobs import Jobs, RunResult


class _Missing:
    def run(self, argv, cwd, on_line, env=None):
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    def read_text(self, path):
        return None


def test_a_command_that_cannot_start_ends_cleanly_and_says_why(tmp_path):
    output = Output()
    events = []
    output.observe(events.append)
    before = threading.active_count()
    finished = Jobs(_Missing(), output).run("builddir", ["meson", "compile"], tmp_path, cancellable=True)
    assert finished.exit_code == -1
    assert not finished.cancelled
    assert [event.kind for event in events] == ["start", "lines", "finish"]
    assert events[1].lines[0] == "meson is not installed: File > Set Up Tools says how to get it"
    assert events[2].summary.startswith("failed")
    assert events[2].tone == "error"
    assert threading.active_count() == before  # the batching thread is gone


def test_a_command_whose_environment_is_refused_is_not_said_to_run(tmp_path):
    def refused():
        raise ValueError("no toolchain may run here")

    output = Output()
    with pytest.raises(ValueError, match="no toolchain"):
        Jobs(_Missing(), output, environment=refused).run("builddir", ["meson"], tmp_path, cancellable=True)
    assert not output.running


def test_meson_on_the_path_comes_first(monkeypatch):
    from candide.plugins import meson

    monkeypatch.setattr(meson.shutil, "which", lambda name: f"/opt/bin/{name}")
    assert meson.meson_program() == ["/opt/bin/meson"]


def test_without_meson_on_the_path_the_bundled_one_runs(monkeypatch):
    import sys

    from candide.plugins import meson

    monkeypatch.setattr(meson.shutil, "which", lambda name: None)
    assert meson.meson_program() == [sys.executable, "-P", "-m", "mesonbuild.mesonmain"]


def test_without_ninja_on_the_path_meson_is_told_the_bundled_one(monkeypatch):
    from candide.plugins import meson

    monkeypatch.setattr(meson.shutil, "which", lambda name: None)
    monkeypatch.delenv("NINJA", raising=False)
    env = meson.ninja_env()
    assert pathlib.Path(env["NINJA"]).name.startswith("ninja")
    assert pathlib.Path(env["NINJA"]).exists()
    monkeypatch.setattr(meson.shutil, "which", lambda name: "/usr/bin/ninja")
    assert meson.ninja_env() == {}


class _Echo:
    """A runner whose command prints one line and exits 0."""

    def run(self, argv, cwd, on_line, env=None):
        on_line("hi")
        return _Done()

    def read_text(self, path):
        return None


class _Done:
    cancelled = False

    def wait(self, timeout=None):
        return 0

    def cancel(self, grace=3.0):
        pass


class _Waiting:
    def __init__(self):
        self.cancelled = False
        self.grace = None
        self._gone = threading.Event()

    def wait(self, timeout=None):
        self._gone.wait(timeout)
        return -1 if self.cancelled else 0

    def cancel(self, grace=3.0):
        self.cancelled = True
        self.grace = grace
        self._gone.set()


class _Starts:
    def __init__(self, handle):
        self._handle = handle
        self.started = threading.Event()

    def run(self, argv, cwd, on_line, env=None):
        self.started.set()
        return self._handle

    def read_text(self, path):
        return None


def test_a_job_writes_on_its_channel_and_summarises_its_own_way(tmp_path):
    output = Output()
    events = []
    output.observe(events.append)
    jobs = Jobs(_Echo(), output, channel="run", summarize=lambda done: f"code {done.exit_code}")
    jobs.run("run", ["prog"], tmp_path, cancellable=True)
    assert [event.channel for event in events] == ["run", "run", "run"]
    assert events[-1].summary == "code 0"
    assert events[-1].tone == "muted"


def test_a_command_can_choose_its_own_channel(tmp_path):
    output = Output()
    events = []
    output.observe(events.append)
    Jobs(_Echo(), output).run("wraps", ["meson", "wrap", "status"], tmp_path, cancellable=True, channel="wraps")
    assert [event.channel for event in events] == ["wraps"] * 3


def test_cancel_all_gives_the_handle_the_jobs_grace(tmp_path):
    handle = _Waiting()
    runner = _Starts(handle)
    jobs = Jobs(runner, Output(), grace=2.0)
    worker = threading.Thread(target=jobs.run, args=("run", ["prog"], tmp_path), kwargs={"cancellable": True})
    worker.start()
    assert runner.started.wait(10)
    jobs.cancel_all()
    worker.join(10)
    assert handle.grace == 2.0


class _Gated:
    """A runner that starts its command only when released: a cancel can come meanwhile."""

    def __init__(self, handle):
        self.handle = handle
        self.entered = threading.Event()
        self.release = threading.Event()

    def run(self, argv, cwd, on_line, env=None):
        self.entered.set()
        self.release.wait(10)
        return self.handle

    def read_text(self, path):
        return None


def test_a_command_that_is_no_longer_wanted_never_starts(tmp_path):
    """The next of several: what stopped them came before this one could be cancelled."""
    output = Output()
    jobs = Jobs(_Missing(), output)
    asked = []
    finished = jobs.run("b", ["meson"], tmp_path, cancellable=True, wanted=lambda: asked.append("b" in jobs._running) or False)
    assert finished.cancelled and asked == [True] and output.last("build") is None  # asked once a cancel would reach it


def test_a_cancel_that_comes_while_the_command_starts_still_cancels_it(tmp_path):
    runner = _Gated(_Waiting())
    jobs = Jobs(runner, Output(), grace=2.0)
    worker = threading.Thread(
        target=jobs.run, args=("run", ["prog"], tmp_path), kwargs={"cancellable": True}, daemon=True
    )
    worker.start()
    assert runner.entered.wait(10)
    jobs.cancel_all()
    runner.release.set()
    worker.join(10)
    assert runner.handle.cancelled


def test_batcher_keeps_raw_for_output_and_plain_for_finished():
    from candide.plugins.meson_jobs import _Batcher

    output = Output()
    events = []
    output.observe(events.append)
    batcher = _Batcher(output, output.start("t", "build"))
    batcher.add("\x1b[31mred\x1b[0m")
    batcher.close()
    assert [event.lines for event in events if event.kind == "lines"] == [("\x1b[31mred\x1b[0m",)]
    assert batcher.all == ["red"]


def test_what_prints_does_not_wait_for_what_shows_it():
    from candide.plugins.meson_jobs import KEPT_LINES, _Batcher

    output, shown, go = Output(), [], threading.Event()
    output.observe(lambda event: go.wait(10) and shown.extend(event.lines))
    go.set()
    run = output.start("t", "build")
    go.clear()
    batcher = _Batcher(output, run)
    for number in range(KEPT_LINES * 3):
        batcher.add("\x1b[31mred from here" if number == 0 else str(number))
    go.set()
    batcher.close()
    assert shown[-1] == str(KEPT_LINES * 3 - 1) and KEPT_LINES <= len(shown) <= KEPT_LINES * 2
    assert "\x1b[31m" in "".join(shown), "a colour opened in what is left out goes on"
    assert len(batcher.all) == KEPT_LINES * 3


def test_the_middle_of_an_endless_output_is_not_kept(monkeypatch):
    from candide.plugins import meson_jobs

    monkeypatch.setattr(meson_jobs, "MOST_KEPT", 10 * 60)
    kept = meson_jobs._Ends()
    for number in range(1000):
        kept.add(f"{number:010}")
    lines = kept.lines()
    assert lines[:10] == [f"{number:010}" for number in range(10)] and lines[-10:] == [f"{number:010}" for number in range(990, 1000)]
    assert lines[10] == "… 980 lines are not kept …" and len(lines) == 21


def test_a_line_without_an_end_comes_in_pieces(tmp_path):
    from candide.core.runner import LocalRunner

    lines = []
    LocalRunner().run([sys.executable, "-c", "print('x' * (3 << 20))"], tmp_path, lines.append).wait()
    assert sum(map(len, lines)) == 3 << 20 and max(map(len, lines)) == 1 << 20


class _RecordsEnv:
    def __init__(self):
        self.env = "unset"

    def run(self, argv, cwd, on_line, env=None):
        self.env = env
        return _Done()

    def read_text(self, path):
        return None


def test_jobs_pass_colour_env_under_the_callers_own(tmp_path):
    from candide.core.ansi import COLOUR_ENV, OWN_COLOURS

    runner = _RecordsEnv()
    Jobs(runner, Output()).run("f", ["prog"], tmp_path, cancellable=True)
    assert runner.env == COLOUR_ENV
    Jobs(runner, Output()).run("f", ["prog"], tmp_path, cancellable=True, env={"FORCE_COLOR": "0", "X": "1"})
    assert runner.env == {**COLOUR_ENV, "FORCE_COLOR": "0", "X": "1"}
    Jobs(runner, Output()).run("f", ["prog"], tmp_path, cancellable=True, env={**OWN_COLOURS, "X": "1"})
    assert runner.env == {"X": "1"}, "what runs tests prints as in the user's own terminal"


class _HoldsFirst:
    """Its first command runs until `go`; the others end at once."""

    def __init__(self):
        self.go, self.begun = threading.Event(), threading.Event()

    def run(self, argv, cwd, on_line, env=None):
        if self.begun.is_set():
            return _Done()
        done = _Done()
        done.wait = lambda timeout=None: self.go.wait(10) and 0
        self.begun.set()
        return done

    def read_text(self, path):
        return None


def test_a_command_that_waits_for_another_is_said_under_that_one(tmp_path):
    output, events = Output(), []
    output.observe(events.append)
    runner = _HoldsFirst()
    jobs = Jobs(runner, output)
    setup = threading.Thread(target=lambda: jobs.run("b", ["meson", "setup"], tmp_path, cancellable=False))
    build = threading.Thread(target=lambda: jobs.run("b", ["ninja"], tmp_path, cancellable=True))
    setup.start()
    assert runner.begun.wait(5)
    build.start()
    deadline = time.monotonic() + 5
    while not any("ninja" in line for event in events for line in event.lines) and time.monotonic() < deadline:
        time.sleep(0.01)
    runner.go.set()
    setup.join(5)
    build.join(5)
    assert [(event.kind, event.title or event.lines) for event in events if event.kind != "finish"] == [
        ("start", "meson setup"), ("lines", ("Next, once this is done: ninja",)), ("start", "ninja"),
    ]


def test_a_few_failed_tests_are_named_and_the_others_counted():
    said = lambda *names: str(RunResult("meson test", 1, False, 2.0, failed_tests=names))
    assert said("a", "b", "c") == "failed: tests a, b, c (2.0 s)"
    assert said(*"abcdefg") == "failed: tests a, b, c and 4 more (2.0 s)"


@pytest.mark.parametrize("ran, said", [
    ({"passed_tests": 48}, "done: 48 tests passed (2.0 s)"),
    ({"passed_tests": 1}, "done: 1 test passed (2.0 s)"),
    ({"passed_tests": 46, "failed_tests": ("a", "b")}, "done: 2 of 48 tests: a, b (2.0 s)"),
    ({"passed_tests": 1, "runs": 5}, "done: 5 runs, none failed (2.0 s)"),
])
def test_how_many_tests_passed_is_said(ran, said):
    assert str(RunResult("meson test", 0, False, 2.0, **ran)) == said

