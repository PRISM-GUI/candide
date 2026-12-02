import importlib.metadata
import sys
import types

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core, open_workspace
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.plugins import load_plugins
from candide.core.workspace import Workspace


def _core(tmp_path):
    workspace = Workspace(tmp_path)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        Facts(None),
        Panels(),
        Commands(),
        languages,
    )


def test_core_offers_the_facts_query_command(tmp_path):
    core = _core(tmp_path)

    assert core.commands.run("facts.query", sql="select 1 as answer") == [{"answer": 1}]
    info = next(info for info in core.commands.list() if info.name == "facts.query")
    assert info.mutating is False
    with pytest.raises(PermissionError):
        core.commands.run("facts.query", sql="drop table facts")


def test_a_failing_plugin_does_not_stop_the_others(tmp_path, monkeypatch):
    activated = []

    class EntryPoint:
        def __init__(self, name, activate):
            self.name = name
            self._activate = activate

        def load(self):
            return self._activate

    def explode(core):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda group: [
            EntryPoint("broken", explode),
            EntryPoint("working", activated.append),
        ],
    )
    core = _core(tmp_path)

    assert load_plugins(core) == (["working"], [("broken", "boom")])
    assert activated == [core]


def test_plugin_teardowns_run_in_reverse_on_close(tmp_path, monkeypatch):
    events = []

    class EntryPoint:
        def __init__(self, name, activate):
            self.name = name
            self._activate = activate

        def load(self):
            return self._activate

    def first(core):
        return lambda: events.append("first down")

    def second(core):
        events.append("second up")
        return lambda: events.append("second down")

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda group: [EntryPoint("first", first), EntryPoint("second", second)],
    )
    core = _core(tmp_path)
    load_plugins(core)

    core.close()

    assert events == ["second up", "second down", "first down"]


def test_core_states_the_thread_rule():
    assert "UI thread only" in Core.__doc__
    assert "observers may fire on any thread" in Core.__doc__


def test_open_workspace_composes_and_closes(tmp_path):
    core = open_workspace(tmp_path)

    assert core.plugin_failures == []
    assert core.facts.query("select 1 as answer") == [{"answer": 1}]
    assert (tmp_path / ".candide" / "facts.duckdb").is_file()

    core.close()
    core.close()


def test_a_panel_name_is_added_once():
    panels = Panels()
    panels.add("files", "Files", lambda vb: None, "left")

    with pytest.raises(ValueError):
        panels.add("files", "Other files", lambda vb: None, "left")

    assert [name for name, _, _ in panels.entries()] == ["files"]


def test_default_layout_places_areas_around_the_editor(monkeypatch):
    fake = types.ModuleType("prism")
    fake.dock_group = lambda *names, active=0: {"group": list(names)}
    fake.dock_split = lambda *parts, vertical=False, sizes=None: {
        "vertical": vertical,
        "parts": list(parts),
    }
    monkeypatch.setitem(sys.modules, "prism", fake)
    panels = Panels()
    panels.add("files", "Files", lambda vb: None, "left")
    panels.add("editor", "Editor", lambda vb: None, "center")
    panels.add("diagnostics", "Diagnostics", lambda vb: None, "bottom")

    assert panels.default_layout() == {
        "vertical": True,
        "parts": [
            {
                "vertical": False,
                "parts": [{"group": ["files"]}, {"group": ["editor"]}],
            },
            {"group": ["diagnostics"]},
        ],
    }


def test_default_layout_keeps_the_centre_for_the_documents(monkeypatch):
    fake = types.ModuleType("prism")
    fake.dock_group = lambda *names, active=0: {"group": list(names)}
    fake.dock_split = lambda *parts, vertical=False, sizes=None: {
        "vertical": vertical,
        "parts": list(parts),
    }
    monkeypatch.setitem(sys.modules, "prism", fake)
    panels = Panels()
    panels.add("files", "Files", lambda vb: None, "left")
    panels.add("problems", "Problems", lambda vb: None, "bottom")

    assert panels.default_layout(documents="start") == {
        "vertical": True,
        "parts": [
            {
                "vertical": False,
                "parts": [{"group": ["files"]}, {"group": ["start"]}],
            },
            {"group": ["problems"]},
        ],
    }


def test_the_candide_folder_ignores_itself_in_git(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    try:
        assert (tmp_path / ".candide" / ".gitignore").read_text() == "*\n"
    finally:
        core.close()


def test_a_gitignore_already_in_the_candide_folder_is_kept(tmp_path):
    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / ".gitignore").write_text("facts.duckdb\n")
    core = open_workspace(tmp_path)
    try:
        assert (tmp_path / ".candide" / ".gitignore").read_text() == "facts.duckdb\n"
    finally:
        core.close()
