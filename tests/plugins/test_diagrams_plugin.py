"""The diagrams plugin: diagram.show / show_file / check / selection, with checks on worker threads."""

import contextlib
import threading
import time
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from candide.core.code_model import CodeModel, Symbol
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.core.code_model import Unavailable
from candide.plugins.diagrams import CoreLsp, DiagramsPlugin

pytestmark = pytest.mark.timeout(60)

TWO_BOXES = 'flowchart LR\nA[A] --> B[B]\nclick A "a.py#f"\nclick B "b.py#g"\n'


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
    )


def at(path, line):
    return Location(path, Range(Position(line, 0), Position(line, 1)))


class FakeLsp:
    def __init__(self, symbols=None):
        self.table = symbols or {
            "a.py": [Symbol("f", "function", at("a.py", 3))],
            "b.py": [Symbol("g", "function", at("b.py", 7))],
        }
        self.symbol_calls: dict[str, int] = {}
        self.gates: dict[str, threading.Event] = {}
        self.reached: dict[str, threading.Event] = {}
        self.reference_gate: threading.Event | None = None
        self.uses: list[Location] = []
        self.busy = False

    def has_server(self, path):
        return True

    def indexing(self, path):
        return self.busy

    def exists(self, path):
        return path in self.table

    def symbols(self, path):
        self.symbol_calls[path] = self.symbol_calls.get(path, 0) + 1
        self.reached.setdefault(path, threading.Event()).set()
        if path in self.gates:
            self.gates[path].wait(10)
        return self.table.get(path, [])

    def workspace_symbols(self, name):
        return []

    def references(self, at):
        if self.reference_gate is not None:
            self.reference_gate.wait(10)
        return self.uses

    def supertypes(self, at):
        return []

    def definition(self, at):
        return []

    def imports(self, path):
        return set()

    def text(self, path):
        return ""


def plugin_with(tmp_path, lsp=None):
    core = _core(tmp_path)
    plugin = DiagramsPlugin(core, lsp=lsp or FakeLsp())
    return core, plugin


def test_while_a_server_starts_the_project_is_still_being_read(tmp_path, monkeypatch):
    core = _core(tmp_path)
    lsp = CoreLsp(core)
    assert not lsp.indexing("")
    monkeypatch.setattr(type(core.code_model), "settling", True)
    assert lsp.indexing("")


def test_show_reports_counts_and_runs_the_checks(tmp_path):
    core, plugin = plugin_with(tmp_path)
    assert plugin.show(TWO_BOXES) == {"status": "ok", "errors": [], "boxes": 2, "arrows": 1}
    report = plugin.check(wait_seconds=5)
    assert report["partial"] is False
    assert report["status"] == "ok"
    assert report["unconfirmed"] == [{"from": "A", "to": "B", "n": 0, "line": 2, "kind": "uses"}]
    assert report["broken"] == []
    plugin.show('flowchart LR\nA --> B\nclick A "a.py#nope"\nclick B "b.py#g"\n')
    report = plugin.check(wait_seconds=5)
    assert [(b["id"], b["line"], b["anchor"]) for b in report["broken"]] == [("A", 2, "a.py#nope")]
    assert "nope" in report["broken"][0]["reason"]
    plugin.stop()


def _two_diagram_plugin(tmp_path, lsp=None):
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES, name="first")
    plugin.show("flowchart LR\nX --> Y\nclick X \"b.py#g\"\n", name="second")
    return core, plugin


def test_two_diagrams_each_keep_their_own_boxes_arrows_and_selection(tmp_path):
    core, plugin = _two_diagram_plugin(tmp_path)
    plugin.checks("agent:first", 5)
    plugin.checks("agent:second", 5)
    plugin.select("box", "A", "agent:first")
    plugin.select("box", "X", "agent:second")
    assert set(plugin.boxes("agent:first")) == {"A", "B"}
    assert set(plugin.boxes("agent:second")) == {"X", "Y"}
    assert set(plugin.arrows("agent:first")) == {("A", "B", 0)}
    assert set(plugin.arrows("agent:second")) == {("X", "Y", 0)}
    plugin.focus("agent:first")
    assert plugin.selection()["id"] == "A"
    plugin.focus("agent:second")
    assert plugin.selection()["id"] == "X"
    plugin.stop()


def test_focus_switches_what_check_and_current_answer_for(tmp_path):
    core, plugin = _two_diagram_plugin(tmp_path)
    assert plugin.current().diagram == "agent:second"
    plugin.focus("agent:first")
    assert plugin.current().diagram == "agent:first"
    assert [u["from"] for u in plugin.check(wait_seconds=5)["unconfirmed"]] == ["A"]
    plugin.focus("agent:second")
    assert plugin.check(wait_seconds=5)["unconfirmed"] == []
    plugin.stop()


def test_show_under_one_name_keeps_one_diagram_and_the_default_name_is_diagram(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show(TWO_BOXES, name="n")
    plugin.show("flowchart LR\nP --> Q\n", name="n")
    assert plugin.current("agent:n").source.startswith("flowchart LR\nP")
    plugin.show(TWO_BOXES)
    assert plugin.current("agent:diagram") is plugin.current()
    plugin.stop()


def test_show_file_keys_a_markdown_block_by_its_number(tmp_path):
    (tmp_path / "d.md").write_text("```mermaid\nflowchart LR\nX --> Y\n```\n\n```mermaid\nflowchart LR\nA --> B\n```\n")
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\n")
    core, plugin = plugin_with(tmp_path)
    plugin.show_file("d.md", 1)
    plugin.show_file("d.md", 0)
    plugin.show_file("d.mmd")
    assert plugin.current("d.md#2").first_line == 7
    assert plugin.current("d.md#1").first_line == 2
    assert plugin.current("d.mmd").path == "d.mmd"
    plugin.stop()


def test_a_saved_markdown_file_reshows_every_block_shown_without_taking_the_focus(tmp_path):
    block = "```mermaid\nflowchart LR\n%s --> %s\n```\n\n"
    (tmp_path / "d.md").write_text(block % ("X", "Y") + block % ("A", "B"))
    core, plugin = plugin_with(tmp_path)
    plugin.show_file("d.md", 0)
    plugin.show_file("d.md", 1)
    plugin.focus("d.md#1")
    (tmp_path / "d.md").write_text(block % ("X", "Z") + block % ("A", "C"))
    for callback in list(core.workspace._observers):
        callback({"d.md"})
    assert [b.id for b in plugin.current("d.md#1").parsed.boxes] == ["X", "Z"]
    assert [b.id for b in plugin.current("d.md#2").parsed.boxes] == ["A", "C"]
    assert plugin.current().diagram == "d.md#1"
    plugin.stop()


def test_forget_drops_a_diagram_and_a_run_finishing_later_changes_nothing(tmp_path):
    lsp = FakeLsp()
    lsp.gates["a.py"] = threading.Event()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES, name="gone")
    plugin.show("flowchart LR\nX --> Y\n", name="kept")
    assert _wait_for(lambda: "a.py" in lsp.reached)
    plugin.forget("agent:gone")
    lsp.gates["a.py"].set()
    plugin._executor.shutdown(wait=True)
    assert plugin.current("agent:gone") is None
    assert plugin.boxes("agent:gone") == {}
    assert plugin.current().diagram == "agent:kept"
    plugin.stop()


def test_selecting_in_a_diagram_focuses_it(tmp_path):
    core, plugin = _two_diagram_plugin(tmp_path)
    assert plugin.current().diagram == "agent:second"
    plugin.select("box", "A", "agent:first")
    assert plugin.current().diagram == "agent:first"
    assert plugin.selection()["id"] == "A"
    plugin.stop()


def test_a_show_of_another_diagram_then_a_click_in_the_first_answers_for_the_first(tmp_path):
    core, plugin = _two_diagram_plugin(tmp_path)
    plugin.focus("agent:first")
    plugin.show("flowchart LR\nX --> Y\n", name="second")
    plugin.select("box", "A", "agent:first")
    assert plugin.selection()["id"] == "A"
    plugin.stop()


def test_closing_the_focused_diagram_focuses_the_one_used_most_recently(tmp_path):
    core, plugin = plugin_with(tmp_path)
    for name in ("a", "b", "c"):
        plugin.show(TWO_BOXES, name=name)
    plugin.select("box", "A", "agent:a")
    plugin.focus("agent:c")
    plugin.forget("agent:c")
    assert plugin.current().diagram == "agent:a"
    plugin.forget("agent:a")
    assert plugin.current().diagram == "agent:b"
    plugin.stop()


def test_a_reshow_never_brings_back_a_forgotten_diagram(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\n")
    core, plugin = plugin_with(tmp_path)
    plugin.show_file("d.mmd")
    plugin.checks("d.mmd", 5)
    told = []
    plugin.observe(told.append)
    read = plugin._blocks

    def read_then_close(key):
        found = read(key)
        plugin.forget("d.mmd")
        return found

    plugin._blocks = read_then_close
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\nB --> C\n")
    for callback in list(core.workspace._observers):
        callback({"d.mmd"})
    plugin._executor.shutdown(wait=True)
    assert plugin.current("d.mmd") is None
    assert plugin.current() is None
    assert "d.mmd" not in told
    plugin.stop()


def test_only_a_show_is_announced_as_shown_not_a_reshow_or_a_result(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\n")
    core, plugin = plugin_with(tmp_path)
    shown = []
    plugin.observe_shown(shown.append)
    plugin.show_file("d.mmd")
    plugin.show(TWO_BOXES, name="n")
    plugin.checks("agent:n", 5)
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\nB --> C\n")
    for callback in list(core.workspace._observers):
        callback({"d.mmd"})
    assert shown == ["d.mmd", "agent:n"]
    plugin.stop()


def test_observers_are_told_which_diagram_changed(tmp_path):
    core, plugin = plugin_with(tmp_path)
    told = set()
    plugin.observe(told.add)
    plugin.show(TWO_BOXES, name="one")
    plugin.checks("agent:one", 5)
    plugin.show(TWO_BOXES, name="two")
    plugin.checks("agent:two", 5)
    assert told == {"agent:one", "agent:two"}
    plugin.stop()


def test_a_parse_error_shows_nothing(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show(TWO_BOXES)
    good = plugin.current()
    report = plugin.show("flowchart LR\nA ~~> B\n")
    assert report["status"] == "error"
    assert report["errors"][0]["line"] == 2
    assert plugin.current() is good
    plugin.stop()


def test_check_without_a_diagram(tmp_path):
    core, plugin = plugin_with(tmp_path)
    assert plugin.check() == {
        "status": "none",
        "broken": [],
        "ambiguous": [],
        "unconfirmed": [],
        "unknown": [],
        "unanchored": [],
        "unchecked": [],
        "partial": False,
        "long_labels": [],
    }
    plugin.stop()


def test_check_waits_then_reports_partial(tmp_path):
    lsp = FakeLsp()
    lsp.reference_gate = threading.Event()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES)
    assert plugin.check(wait_seconds=0.1)["partial"] is True
    lsp.reference_gate.set()
    assert plugin.check(wait_seconds=5)["partial"] is False
    plugin.stop()


def test_a_new_diagram_drops_the_old_results(tmp_path):
    lsp = FakeLsp(
        {
            "a.py": [Symbol("f", "function", at("a.py", 1))],
            "c.py": [Symbol("h", "function", at("c.py", 1))],
        }
    )
    lsp.gates["a.py"] = threading.Event()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show('flowchart LR\nA --> B\nclick A "a.py#f"\nclick B "a.py#f"\n')
    assert lsp.reached.setdefault("a.py", threading.Event()).wait(5)
    plugin.show('flowchart LR\nC --> D\nclick C "c.py#h"\nclick D "c.py#h"\n')
    assert plugin.check(wait_seconds=5)["partial"] is False
    lsp.gates["a.py"].set()
    plugin._executor.shutdown(wait=True)
    assert set(plugin.boxes()) == {"C", "D"}
    assert all(key[0] in "CD" for key in plugin.arrows())
    plugin.stop()


def test_answers_are_cached_until_an_edit(tmp_path):
    lsp = FakeLsp()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert lsp.symbol_calls == {"a.py": 1, "b.py": 1}
    core.documents._notify("change", SimpleNamespace(path="z.py"))
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert lsp.symbol_calls == {"a.py": 2, "b.py": 2}
    plugin.stop()


def test_a_workspace_change_clears_the_cache(tmp_path):
    lsp = FakeLsp()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    for callback in list(core.workspace._observers):
        callback({"other.txt"})
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert lsp.symbol_calls["a.py"] == 2
    plugin.stop()


def test_partial_answers_are_not_cached(tmp_path):
    lsp = FakeLsp({"a.py": []})
    lsp.busy = True
    core, plugin = plugin_with(tmp_path, lsp)
    source = 'flowchart LR\nA --> A\nclick A "a.py#f"\n'
    plugin.show(source)
    assert plugin.check(wait_seconds=5)["partial"] is True
    plugin.show(source)
    plugin.check(wait_seconds=5)
    assert lsp.symbol_calls["a.py"] == 2
    plugin.stop()


def test_show_file_mmd_and_markdown_block(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/d.mmd").write_text(TWO_BOXES)
    markdown = "# T\n\n```mermaid\nflowchart LR\nX --> Y\n```\n\ntext\n\n```mermaid\nflowchart LR\nA ~~> B\n```\n"
    (tmp_path / "docs/d.md").write_text(markdown)
    core, plugin = plugin_with(tmp_path)
    assert plugin.show_file("docs/d.mmd")["boxes"] == 2
    assert plugin.current().path == "docs/d.mmd"
    report = plugin.show_file("docs/d.md", index=1)
    assert report["status"] == "error"
    assert report["errors"][0]["line"] == 12
    assert plugin.show_file("docs/d.md", index=0)["boxes"] == 2
    assert plugin.current().first_line == 4 and plugin.current().index == 0
    report = plugin.show_file("docs/d.md", index=5)
    assert report == {
        "status": "error",
        "errors": [{"line": 0, "message": "no mermaid block 5"}],
        "boxes": 0,
        "arrows": 0,
    }
    assert plugin.show_file("nope.mmd")["status"] == "error"
    plugin.stop()


def test_show_file_uses_the_open_document_text(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\n")
    core, plugin = plugin_with(tmp_path)
    core.documents.open("d.mmd")
    core.documents.change("d.mmd", "flowchart LR\nA --> B\nB --> C\n")
    assert plugin.show_file("./d.mmd")["boxes"] == 3
    assert plugin.current().path == "d.mmd"
    plugin.stop()


def test_a_shown_file_reshows_when_it_changes_on_disk(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\n")
    core, plugin = plugin_with(tmp_path)
    plugin.show_file("d.mmd")
    (tmp_path / "d.mmd").write_text("flowchart LR\nA --> B\nB --> C\n")
    for callback in list(core.workspace._observers):
        callback({"d.mmd"})
    assert [b.id for b in plugin.current().parsed.boxes] == ["A", "B", "C"]
    plugin.stop()


def test_selection_box_and_arrow(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    plugin.select("box", "A")
    assert plugin.selection() == {
        "kind": "box",
        "id": "A",
        "label": "A",
        "anchor": "a.py#f",
        "path": "a.py",
        "line": 4,
        "mermaid_line": 2,
        "check": "ok",
    }
    plugin.select("arrow", ("A", "B", 0))
    assert plugin.selection() == {
        "kind": "arrow",
        "from": "A",
        "to": "B",
        "n": 0,
        "label": "",
        "mermaid_line": 2,
        "check": "unconfirmed",
    }
    plugin.select("none", None)
    assert plugin.selection() == {"kind": "none"}
    plugin.stop()


def test_selection_survives_a_reshow_by_id(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show(TWO_BOXES)
    plugin.select("box", "A")
    plugin.show("flowchart LR\nA --> C\n")
    assert plugin.selection()["id"] == "A"
    plugin.show("flowchart LR\nX --> Y\n")
    assert plugin.selection() == {"kind": "none"}
    plugin.stop()


def test_commands_are_registered(tmp_path):
    core, plugin = plugin_with(tmp_path)
    names = {c.name for c in core.commands.list()}
    assert {"diagram.show", "diagram.show_file", "diagram.check", "diagram.selection"} <= names
    assert core.commands.run("diagram.show", source=TWO_BOXES)["boxes"] == 2
    plugin.stop()


def test_observers_fire_on_show_and_on_results(tmp_path):
    core, plugin = plugin_with(tmp_path)
    told = []
    unsubscribe = plugin.observe(lambda key: told.append(threading.current_thread().name))
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert len(told) >= 3
    assert told.count(threading.current_thread().name) == 1
    assert all(name.startswith("candide-diagrams") for name in told if name != threading.current_thread().name)
    unsubscribe()
    count = len(told)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert len(told) == count
    plugin.stop()


FILE_ARROW = 'flowchart LR\nA --> B\nclick A "a.py"\nclick B "b.py"\n'


def _file_arrow_plugin(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("y = 1\n")
    core = _core(tmp_path)
    return core, DiagramsPlugin(core)


def test_a_file_to_file_arrow_without_a_module_map_is_unknown_not_unconfirmed(tmp_path):
    core, plugin = _file_arrow_plugin(tmp_path)
    plugin.show(FILE_ARROW)
    report = plugin.check(wait_seconds=5)
    assert report["unconfirmed"] == []
    assert [(u["from"], u["to"]) for u in report["unknown"]] == [("A", "B")]
    assert "module map" in report["unknown"][0]["reason"]
    plugin.stop()


def test_a_file_to_file_arrow_while_the_module_map_scans_is_partial_and_not_cached(tmp_path):
    core, plugin = _file_arrow_plugin(tmp_path)
    core.module_map = SimpleNamespace(partial=True, uses=lambda: [])
    plugin.show(FILE_ARROW)
    report = plugin.check(wait_seconds=5)
    assert report["unconfirmed"] == [] and report["partial"] is True
    core.module_map.partial = False
    plugin.show(FILE_ARROW)
    report = plugin.check(wait_seconds=5)
    assert [(u["from"], u["to"]) for u in report["unconfirmed"]] == [("A", "B")]
    assert report["partial"] is False
    plugin.stop()


def test_a_file_to_file_arrow_with_a_finished_module_map_is_confirmed(tmp_path):
    core, plugin = _file_arrow_plugin(tmp_path)
    core.module_map = SimpleNamespace(partial=False, uses=lambda: [("a.py", "b.py")])
    plugin.show(FILE_ARROW)
    report = plugin.check(wait_seconds=5)
    assert report["unconfirmed"] == [] and report["unknown"] == []
    plugin.stop()


def test_a_failing_check_is_reported_as_unknown_not_as_complete(tmp_path):
    lsp = FakeLsp()
    lsp.references = lambda at: (_ for _ in ()).throw(ValueError("boom"))
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES)
    report = plugin.check(wait_seconds=5)
    assert [(u["from"], u["to"]) for u in report["unknown"]] == [("A", "B")]
    assert "boom" in report["unknown"][0]["reason"]
    plugin.stop()


def test_show_file_refuses_a_path_outside_the_workspace(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    (tmp_path / "x.mmd").write_text("flowchart LR\nA --> B\n")
    core, plugin = plugin_with(root)
    for path in ("../x.mmd", str(tmp_path / "x.mmd")):
        report = plugin.show_file(path)
        assert report["status"] == "error"
        assert report["errors"] == [{"line": 0, "message": "outside the workspace"}]
    assert plugin.current() is None
    plugin.stop()


def test_a_stale_job_stops_before_the_next_box(tmp_path):
    lsp = FakeLsp(
        {
            "a.py": [Symbol("f", "function", at("a.py", 1))],
            "b.py": [Symbol("g", "function", at("b.py", 1))],
            "c.py": [Symbol("h", "function", at("c.py", 1))],
        }
    )
    core, plugin = plugin_with(tmp_path, lsp)
    replaced = threading.Event()

    def replace_after_the_first_box(key):
        if replaced.is_set() or not plugin.boxes():
            return
        replaced.set()
        plugin.show('flowchart LR\nC --> C\nclick C "c.py#h"\n')

    plugin.observe(replace_after_the_first_box)
    plugin.show('flowchart LR\nA --> B\nclick A "a.py#f"\nclick B "b.py#g"\n')
    assert replaced.wait(5)
    plugin.check(wait_seconds=5)
    plugin._executor.shutdown(wait=True)
    assert "b.py" not in lsp.symbol_calls
    plugin.stop()


def test_show_after_stop_reports_an_error_and_shows_nothing(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.stop()
    report = plugin.show(TWO_BOXES)
    assert report["status"] == "error"
    assert plugin.current() is None


def test_check_reports_the_diagram_on_show_when_it_was_replaced_during_the_wait(tmp_path):
    lsp = FakeLsp({"a.py": [Symbol("f", "function", at("a.py", 1))], "c.py": []})
    lsp.gates["a.py"] = threading.Event()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show('flowchart LR\nA --> A\nclick A "a.py#f"\n')
    assert _wait_for(lambda: "a.py" in lsp.reached)
    reports = []
    waiter = threading.Thread(target=lambda: reports.append(plugin.check(wait_seconds=10)))
    waiter.start()
    plugin.show('flowchart LR\nC --> C\nclick C "c.py#nope"\n')
    lsp.gates["a.py"].set()
    waiter.join(15)
    assert [b["id"] for b in reports[0]["broken"]] == ["C"]
    assert reports[0]["partial"] is False
    plugin.stop()


def _wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    return condition()


def test_unanchored_boxes_and_unchecked_arrows_are_listed(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show('flowchart LR\nA[Some text] --> B[Other text]\nA -.-> B\n')
    report = plugin.check(wait_seconds=5)
    assert report["unanchored"] == [{"id": "A", "line": 2}, {"id": "B", "line": 2}]
    assert [(u["from"], u["to"], u["line"]) for u in report["unchecked"]] == [("A", "B", 2), ("A", "B", 3)]
    assert [u["reason"] for u in report["unchecked"]] == [
        "the source box is unanchored",
        "dotted arrows are not checked",
    ]
    assert report["partial"] is False
    plugin.stop()


def test_a_dotted_arrow_between_resolved_boxes_says_why_it_is_unchecked(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show('flowchart LR\nA -.-> B\nclick A "a.py#f"\nclick B "b.py#g"\n')
    report = plugin.check(wait_seconds=5)
    assert [u["reason"] for u in report["unchecked"]] == ["dotted arrows are not checked"]
    plugin.stop()


@pytest.mark.parametrize("anchor", ["../x.py#f", "../x.py", "/etc/passwd"])
def test_an_anchor_outside_the_workspace_is_broken_without_asking_the_server(tmp_path, anchor):
    root = tmp_path / "ws"
    root.mkdir()
    (tmp_path / "x.py").write_text("def f(): ...\n")
    lsp = FakeLsp({"a.py": []})
    lsp.exists = lambda path: pytest.fail(f"asked about {path}")
    lsp.symbols = lambda path: pytest.fail(f"opened {path}")
    core, plugin = plugin_with(root, lsp)
    plugin.show(f'flowchart LR\nA --> A\nclick A "{anchor}"\n')
    report = plugin.check(wait_seconds=5)
    assert [(b["id"], b["reason"]) for b in report["broken"]] == [("A", "outside the workspace")]
    plugin.stop()


def test_a_new_diagram_reaches_the_observers_while_the_workers_are_busy(tmp_path):
    lsp = FakeLsp({"a.py": [Symbol("f", "function", at("a.py", 1))]})
    lsp.gates["a.py"] = threading.Event()
    core, plugin = plugin_with(tmp_path, lsp)
    stale = 'flowchart LR\nA --> A\nclick A "a.py#f"\n'
    plugin.show(stale)
    plugin.show(stale + "\n")
    assert _wait_for(lambda: lsp.symbol_calls.get("a.py", 0) >= 2)
    told = threading.Event()
    plugin.observe(lambda key: told.set())
    plugin.show("flowchart LR\nX --> Y\n")
    assert told.wait(2)
    lsp.gates["a.py"].set()
    plugin.stop()


def test_a_saved_edit_rechecks_the_diagram_on_show_without_a_new_diagram(tmp_path):
    lsp = FakeLsp()
    lsp.uses = [at("a.py", 3)]
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    lsp.uses = []
    generation = plugin.current().generation
    for callback in list(core.workspace._observers):
        callback({"a.py"})
    report = plugin.check(wait_seconds=5)
    assert plugin.current().generation == generation
    assert [(u["from"], u["to"]) for u in report["unconfirmed"]] == [("A", "B")]
    plugin.stop()


def test_a_keystroke_does_not_recheck(tmp_path):
    lsp = FakeLsp()
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    run = plugin.current().run
    core.documents._notify("change", SimpleNamespace(path="a.py"))
    assert plugin.current().run == run
    plugin.stop()


class FakeProvider:
    def __init__(self, ready):
        self.ready, self.asked = ready, []

    def wait_ready(self, timeout):
        return self.ready

    def document_symbols_async(self, path):
        future = Future()
        future.set_result([])
        return future

    def workspace_symbols_async(self, name):
        future = Future()
        self.asked.append(name)
        future.set_result([Symbol(name, "class", at("a.py", 0))] if self.ready else [])
        return future


class FakeGraph:
    def __init__(self, provider):
        self.provider, self.opened_paths, self.cannot_open = provider, [], set()

    @contextlib.contextmanager
    def opened(self, path, seconds):
        if path in self.cannot_open:
            raise Unavailable(f"no server for {path}")
        self.opened_paths.append(path)
        self.provider.ready = True
        yield


def _lsp_with(tmp_path, provider, files=("a.py",)):
    for name in files:
        (tmp_path / name).write_text("class Base: ...\n")
    core = _core(tmp_path)
    if provider is not None:
        core.code_model.add_provider("python", provider)
    core.symbol_graph = FakeGraph(provider)
    return core, CoreLsp(core)


def test_workspace_symbols_without_any_provider_is_unavailable_not_empty(tmp_path):
    core, lsp = _lsp_with(tmp_path, None)
    with pytest.raises(Unavailable):
        lsp.workspace_symbols("Base")


def test_workspace_symbols_without_a_running_server_or_a_file_for_one_is_unavailable(tmp_path):
    core, lsp = _lsp_with(tmp_path, FakeProvider(ready=False), files=("notes.txt",))
    with pytest.raises(Unavailable):
        lsp.workspace_symbols("Base")


def test_workspace_symbols_holds_a_file_of_the_servers_language_open(tmp_path):
    provider = FakeProvider(ready=False)
    core, lsp = _lsp_with(tmp_path, provider, files=("notes.txt", "a.py"))
    assert [s.name for s in lsp.workspace_symbols("Base")] == ["Base"]
    assert core.symbol_graph.opened_paths == ["a.py"]


def test_workspace_symbols_with_a_running_server_and_no_file_just_asks(tmp_path):
    core, lsp = _lsp_with(tmp_path, FakeProvider(ready=True), files=("notes.txt",))
    assert [s.name for s in lsp.workspace_symbols("Base")] == ["Base"]
    assert core.symbol_graph.opened_paths == []


def _two_servers(tmp_path):
    for name in ("a.py", "b.cpp"):
        (tmp_path / name).write_text("class Base: ...\n")
    core = _core(tmp_path)
    python, cpp = FakeProvider(ready=False), FakeProvider(ready=False)
    core.code_model.add_provider(core.languages.for_path("a.py").name, python)
    core.code_model.add_provider(core.languages.for_path("b.cpp").name, cpp)
    core.symbol_graph = FakeGraph(python)
    return core, CoreLsp(core)


def test_one_server_that_cannot_start_does_not_make_every_lookup_unknown(tmp_path):
    core, lsp = _two_servers(tmp_path)
    core.symbol_graph.cannot_open = {"b.cpp"}
    assert [s.name for s in lsp.workspace_symbols("Base")] == ["Base"]


def test_every_server_failing_to_start_is_unavailable(tmp_path):
    core, lsp = _two_servers(tmp_path)
    core.symbol_graph.cannot_open = {"a.py", "b.cpp"}
    with pytest.raises(Unavailable):
        lsp.workspace_symbols("Base")


def test_held_files_are_opened_once_for_all_the_lookups_of_a_run(tmp_path):
    core, lsp = _two_servers(tmp_path)
    with lsp.held():
        for name in ("Base", "Child", "Other"):
            lsp.workspace_symbols(name)
    assert sorted(core.symbol_graph.opened_paths) == ["a.py", "b.cpp"]


def test_a_run_with_no_name_lookup_opens_nothing(tmp_path):
    core, lsp = _two_servers(tmp_path)
    with lsp.held():
        pass
    assert core.symbol_graph.opened_paths == []


class CountingLsp(FakeLsp):
    holds = 0

    @contextlib.contextmanager
    def held(self):
        type(self).holds += 1
        yield


def test_each_run_holds_once_however_many_boxes(tmp_path):
    CountingLsp.holds = 0
    core, plugin = plugin_with(tmp_path, CountingLsp())
    plugin.show("classDiagram\nclass A\nclass B\nclass C\nA <|-- B\nB <|-- C\n")
    plugin.check(wait_seconds=5)
    assert CountingLsp.holds == 1
    plugin.stop()


def test_a_change_of_a_file_without_a_language_does_not_recheck(tmp_path):
    core, plugin = plugin_with(tmp_path)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    run = plugin.current().run
    for callback in list(core.workspace._observers):
        callback({"uv.lock", "build.log"})
    assert plugin.current().run == run
    plugin.stop()


def _scanning_map(core):
    watchers = []
    core.module_map = SimpleNamespace(
        partial=True, uses=lambda: [], observe=lambda cb: (watchers.append(cb), lambda: None)[1]
    )
    return watchers


def test_a_partial_report_settles_when_the_module_map_finishes_its_scan(tmp_path):
    core, plugin = _file_arrow_plugin(tmp_path)
    plugin.retry_seconds = 3600
    watchers = _scanning_map(core)
    plugin.show(FILE_ARROW)
    assert plugin.check(wait_seconds=5)["partial"] is True
    core.module_map.partial = False
    for callback in watchers:
        callback()
    report = plugin.check(wait_seconds=5)
    assert report["partial"] is False
    assert [(u["from"], u["to"]) for u in report["unconfirmed"]] == [("A", "B")]
    plugin.stop()


def test_a_run_that_ends_partial_because_a_server_indexes_is_retried(tmp_path):
    lsp = FakeLsp({"a.py": []})
    lsp.busy = True
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.retry_seconds = 0.05
    plugin.show('flowchart LR\nA --> A\nclick A "a.py#f"\n')
    assert plugin.check(wait_seconds=5)["partial"] is True
    lsp.busy = False
    assert _wait_for(lambda: plugin.check()["partial"] is False)
    assert [b["id"] for b in plugin.check()["broken"]] == ["A"]
    plugin.stop()


def test_retries_stop_after_a_few_attempts(tmp_path):
    lsp = FakeLsp({"a.py": []})
    lsp.busy = True
    core, plugin = plugin_with(tmp_path, lsp)
    plugin.retry_seconds = 0.01
    plugin.show('flowchart LR\nA --> A\nclick A "a.py#f"\n')
    time.sleep(1)
    assert lsp.symbol_calls["a.py"] <= 1 + plugin.max_retries
    plugin.stop()


def test_a_failed_start_fails_every_name_lookup_of_the_run(tmp_path):
    core, lsp = _two_servers(tmp_path)
    core.symbol_graph.cannot_open = {"a.py", "b.cpp"}
    with lsp.held():
        for name in ("Base", "Child"):
            with pytest.raises(Unavailable):
                lsp.workspace_symbols(name)


def test_name_boxes_are_unknown_and_not_cached_when_no_server_starts(tmp_path):
    core, lsp = _two_servers(tmp_path)
    core.symbol_graph.cannot_open = {"a.py", "b.cpp"}
    plugin = DiagramsPlugin(core)
    plugin.show("classDiagram\nclass A\nclass B\nA <|-- B\n")
    report = plugin.check(wait_seconds=5)
    assert [u["id"] for u in report["unknown"] if "id" in u] == ["A", "B"]
    assert report["broken"] == [] and plugin._box_cache == {}
    plugin.stop()


def test_a_stopped_plugin_does_not_subscribe_to_the_module_map(tmp_path):
    core, plugin = plugin_with(tmp_path)
    watchers = _scanning_map(core)
    plugin.stop()
    plugin._watch_module_map()
    assert watchers == []


def _png_size(data):
    assert data.startswith(b"\x89PNG")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def test_the_picture_of_a_diagram_by_its_name_or_the_focused_one(tmp_path):
    core = _core(tmp_path)
    plugin = DiagramsPlugin(core, FakeLsp())
    try:
        assert core.commands.run("diagram.picture") == "No diagram is shown"
        plugin.show(TWO_BOXES, "wide")
        plugin.show("flowchart TD\nA[One] --> B[Two]\nB --> C[Three]\nC --> D[Four]\n", "tall")
        width, height = _png_size(core.commands.run("diagram.picture", name="wide").png)
        assert width > height
        width, height = _png_size(core.commands.run("diagram.picture").png)  # the last one shown
        assert height > width
        assert _png_size(core.commands.run("diagram.picture", max_side=1).png)[1] == 200
        assert core.commands.run("diagram.picture", name="gone") == "No diagram named 'gone'"
    finally:
        plugin.stop()


CHART = "xychart-beta\nx-axis [jan, feb]\nbar [3, 4]\nline [1, 2]\n"


def test_a_chart_is_shown_like_a_diagram_with_nothing_to_check(tmp_path):
    core, plugin = plugin_with(tmp_path)
    assert plugin.show(CHART) == {"status": "ok", "errors": [], "boxes": 0, "arrows": 0, "values": 4}
    report = plugin.check(wait_seconds=5)
    assert report["status"] == "ok" and not report["partial"] and not report["unanchored"]
    assert plugin.selection() == {"kind": "none"}
    width, height = _png_size(plugin.picture(max_side=600).png)
    assert width == 600 and 200 < height < 600
    assert plugin.show("pie\n'a' : 1\n'b' 2\n")["errors"] == [{"line": 3, "message": "cannot read this line: \"'b' 2\""}]
    plugin.stop()


def test_a_chart_in_a_markdown_block_says_its_mistakes_with_the_files_lines(tmp_path):
    core, plugin = plugin_with(tmp_path)
    (tmp_path / "p.md").write_text("# Pets\n\n```mermaid\npie\n\"a\" : many\n```\n")
    assert plugin.show_file("p.md")["errors"] == [{"line": 5, "message": "cannot read this line: '\"a\" : many'"}]
    (tmp_path / "p.md").write_text("# Pets\n\n```mermaid\npie\n\"a\" : 2\n```\n")
    assert plugin.show_file("p.md")["values"] == 1
    plugin.stop()


def test_the_check_says_which_labels_are_too_long(tmp_path):
    core, plugin = plugin_with(tmp_path)
    source = "flowchart TD\nA[short]\nB[\"" + "<br/>".join("one two three four five".split()) + "\"]\n"
    assert plugin.show(source)["status"] == "ok"
    assert plugin.check(wait_seconds=5)["long_labels"] == [{"id": "B", "line": 3, "lines": 5}]


_BLOCK = "```mermaid\nflowchart LR\n%s\n```\n\n"


def _written(core, tmp_path, *drawn, name="d.md"):
    (tmp_path / name).write_text("".join(_BLOCK % each for each in drawn))
    for callback in list(core.workspace._observers):
        callback({name})


def _drawn(plugin, key):
    shown = plugin.current(key)
    return shown.index, shown.first_line, [box.id for box in shown.parsed.boxes], [a.line for a in shown.parsed.arrows]


def test_a_diagram_follows_its_block_when_others_come_and_go(tmp_path):
    core, plugin = plugin_with(tmp_path)
    _written(core, tmp_path, "A --> B", "X --> Y")
    plugin.show_file("d.md", 0)
    plugin.show_file("d.md", 1)
    _written(core, tmp_path, "N --> M", "A --> B", "X --> Y")
    assert (_drawn(plugin, "d.md#1"), _drawn(plugin, "d.md#2")) == ((1, 7, ["A", "B"], [8]), (2, 12, ["X", "Y"], [13]))
    assert plugin.checks("d.md#1", 5)["unanchored"][0]["line"] == 8
    assert (plugin.key_of("d.md", 1), plugin.key_of("d.md", 0), plugin.key_of("d.md", 2)) == ("d.md#1", "d.md#1.2", "d.md#2")
    plugin.show_file("d.md", 0)
    assert _drawn(plugin, "d.md#1.2") == (0, 2, ["N", "M"], [3])
    _written(core, tmp_path, "X --> Y --> Z")
    assert _drawn(plugin, "d.md#2")[:3] == (0, 2, ["X", "Y", "Z"])
    assert _drawn(plugin, "d.md#1")[2] == ["A", "B"] and plugin.trouble("d.md#1") == "it is no longer in d.md"
    _written(core, tmp_path, "X --> Y --> Z", "A --> B")
    assert _drawn(plugin, "d.md#1")[:2] == (1, 7) and plugin.trouble("d.md#1") == ""
    plugin.stop()


def test_a_mistake_in_a_newer_version_is_said_with_its_line_until_it_is_gone(tmp_path):
    core, plugin = plugin_with(tmp_path)
    _written(core, tmp_path, "A --> B")
    plugin.show_file("d.md")
    _written(core, tmp_path, "N --> M", "A --> B\nwhat is this")
    assert plugin.trouble("d.md#1") == "line 9: cannot read this line: 'what is this'"
    assert _drawn(plugin, "d.md#1")[2] == ["A", "B"]
    _written(core, tmp_path, "N --> M", "A --> B\nB --> C")
    assert plugin.trouble("d.md#1") == "" and _drawn(plugin, "d.md#1")[:3] == (1, 7, ["A", "B", "C"])
    plugin.stop()
