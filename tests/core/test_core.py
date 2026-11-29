import importlib.metadata
import sys
import types

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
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

    assert load_plugins(core) == ["working"]
    assert activated == [core]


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
