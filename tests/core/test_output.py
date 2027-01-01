import threading

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.output import Output, OutputEvent
from candide.core.panels import Panels
from candide.core.workspace import Workspace


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
    )


def test_observers_see_start_lines_finish_in_order():
    output = Output()
    seen = []
    output.observe(seen.append)
    run = output.start("meson compile")
    output.write(run, ["a", "b"])
    output.finish(run, "done")
    assert run == 1
    assert seen == [
        OutputEvent(1, "start", title="meson compile"),
        OutputEvent(1, "lines", lines=("a", "b")),
        OutputEvent(1, "finish", summary="done", tone="muted"),
    ]
    assert output.start("again") == 2


def test_a_run_started_meanwhile_is_told_after_the_one_before(monkeypatch):
    output, seen = Output(), []
    output.observe(seen.append)
    started = threading.Thread(target=output.start, args=("second",))

    class Channels(dict):
        def __setitem__(self, run, channel):
            super().__setitem__(run, channel)
            if channel == "build" and not started.ident:
                started.start()
                started.join(0.5)  # the other start waits for the lock, when this one holds it to its end

    monkeypatch.setattr(output, "_channels", Channels())
    output.start("first")
    started.join()
    assert [event.title for event in seen] == ["first", "second"]


def test_a_raising_observer_does_not_stop_the_others():
    output = Output()
    seen = []
    output.observe(lambda _event: 1 / 0)
    output.observe(seen.append)
    output.start("x")
    assert len(seen) == 1


def test_post_calls_at_once_without_a_poster(tmp_path):
    core = _core(tmp_path)
    calls = []
    core.post(lambda: calls.append(1))
    assert calls == [1]


def test_post_goes_through_the_poster(tmp_path):
    core = _core(tmp_path)
    queued, calls = [], []
    core.set_poster(queued.append)
    core.post(lambda: calls.append(1))
    assert calls == []
    for call in queued:
        call()
    assert calls == [1]


def test_the_core_has_a_local_runner_and_an_output(tmp_path):
    from candide.core.runner import LocalRunner

    core = _core(tmp_path)
    assert isinstance(core.runner, LocalRunner)
    assert isinstance(core.output, Output)


def test_a_run_names_its_channel_on_every_event():
    output = Output()
    seen = []
    output.observe(seen.append)
    run = output.start("hello.py", "run")
    output.write(run, ["hi"])
    output.finish(run, "exited with code 0")
    assert [event.channel for event in seen] == ["run", "run", "run"]


def test_a_run_without_a_channel_is_a_build():
    output = Output()
    seen = []
    output.observe(seen.append)
    run = output.start("meson compile")
    output.finish(run, "done")
    assert [event.channel for event in seen] == ["build", "build"]


def test_an_observer_that_comes_late_is_told_the_last_run_of_each_channel():
    output = Output()
    for title in ("old", "new"):
        run = output.start(title)
        output.write(run, [f"{title} line"])
        output.finish(run, f"{title} done")
    going = output.start("tests", channel="tests")
    past, live = [], []
    output.observe(live.append, past=past.append)
    output.write(going, ["still"])
    assert [(event.kind, event.title or event.summary or event.lines) for event in past] == [
        ("start", "new"), ("lines", ("new line",)), ("finish", "new done"), ("start", "tests"),
    ]
    assert [event.lines for event in live] == [("still",)]
    assert output.running_on("tests") == [going] and output.running_on("build") == []


def test_only_the_last_lines_of_a_long_run_are_kept():
    output = Output()
    run = output.start("long")
    for number in range(6000):
        output.write(run, [str(number)])
    past = []
    output.observe(lambda _event: None, past=past.append)
    lines = [line for event in past for line in event.lines]
    assert past[0].kind == "start" and len(lines) == 5000 and lines[-1] == "5999"


def test_one_write_of_more_lines_than_a_run_keeps_keeps_the_newest(monkeypatch):
    monkeypatch.setattr("candide.core.output.KEPT_LINES", 3)
    output = Output()
    run = output.start("big")
    output.write(run, [str(number) for number in range(10)])
    assert output.last("build")[1] == ["7", "8", "9"]


def test_a_colour_opened_before_the_lines_kept_goes_on(monkeypatch):
    monkeypatch.setattr("candide.core.output.KEPT_LINES", 3)
    output = Output()
    run = output.start("ninja")
    output.write(run, ["\x1b[31mred", "a"])
    for line in "bcdef":
        output.write(run, [line])
    assert output.last("build")[1] == ["\x1b[31md", "e", "f"]
    output.write(run, ["\x1b[0mg"])
    for line in "hij":
        output.write(run, [line])
    assert output.last("build")[1] == ["h", "i", "j"]


def test_of_runs_together_the_first_that_failed_is_shown():
    output = Output()

    def ran(title, tone):
        run = output.start(title)
        output.write(run, [f"of {title}"])
        output.finish(run, "ended", tone)

    with output.together("build"):
        for title, tone in (("a", "muted"), ("b", "error"), ("c", "error"), ("d", "muted")):
            ran(title, tone)
    start, lines, _summary = output.shown("build")
    assert output.failed("build") and (start.title, lines) == ("b", ["of b"])
    assert output.last("build")[0].title == "d"
    ran("e", "muted")
    assert not output.failed("build") and output.shown("build")[0].title == "e"


def test_the_runs_before_the_last_one_are_kept(monkeypatch):
    """Seen on 2027-01-01: a build's error was gone once the tests had begun."""
    monkeypatch.setattr("candide.core.output.KEPT_RUNS", 3)
    output = Output()
    runs = [output.start(f"run {number}") for number in range(5)]
    output.write(runs[2], ["an older one still prints"])
    output.finish(runs[2], "failed", "error")
    assert [start.title for start, _lines, _end in output.runs()] == ["run 2", "run 3", "run 4"]
    assert output.runs()[0][1:] == (["an older one still prints"], "failed")
    assert output.last("build")[1:] == ([], "") and not output.failed("build")
