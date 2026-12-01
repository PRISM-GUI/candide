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
        OutputEvent(1, "finish", summary="done"),
    ]
    assert output.start("again") == 2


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
