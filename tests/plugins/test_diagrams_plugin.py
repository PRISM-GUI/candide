"""The diagrams plugin: diagram.show / show_file / check / selection, with checks on worker threads."""

import threading
from types import SimpleNamespace

import pytest

from candide.core.code_model import CodeModel, HierarchyItem, Symbol
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins.diagrams import DiagramsPlugin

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


def plugin_with(tmp_path, lsp=None):
    core = _core(tmp_path)
    plugin = DiagramsPlugin(core, lsp=lsp or FakeLsp())
    return core, plugin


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
        "partial": False,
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
    unsubscribe = plugin.observe(lambda: told.append(threading.current_thread().name))
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert len(told) >= 3
    assert all(name.startswith("candide-diagrams") for name in told)
    unsubscribe()
    count = len(told)
    plugin.show(TWO_BOXES)
    plugin.check(wait_seconds=5)
    assert len(told) == count
    plugin.stop()


def test_a_file_to_file_arrow_without_a_module_map_is_checked_with_the_real_lsp(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("y = 1\n")
    core = _core(tmp_path)
    plugin = DiagramsPlugin(core)
    plugin.show('flowchart LR\nA --> B\nclick A "a.py"\nclick B "b.py"\n')
    report = plugin.check(wait_seconds=5)
    assert report["unconfirmed"] == [{"from": "A", "to": "B", "n": 0, "line": 2, "kind": "uses"}]
    assert report["partial"] is False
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
    replaced = []

    def replace_after_the_first_box():
        if plugin.boxes() and not replaced:
            replaced.append(plugin.show('flowchart LR\nC --> C\nclick C "c.py#h"\n'))

    plugin.observe(replace_after_the_first_box)
    plugin.show('flowchart LR\nA --> B\nclick A "a.py#f"\nclick B "b.py#g"\n')
    deadline = threading.Event()
    while not replaced:
        deadline.wait(0.01)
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
