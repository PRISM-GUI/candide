import importlib.metadata
import pathlib
import time

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins.python_lang import activate

BAD = 'x: int = "a"\n'
GOOD = "x: int = 1\n"
DEFS = "def f():\n    return 1\n\nf()\n"


def _core(root):
    workspace = Workspace(root)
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


@pytest.fixture
def core(tmp_path):
    instance = _core(tmp_path)
    plugin = activate(instance)
    yield instance, plugin
    plugin.stop()


def _wait(predicate, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    return None


@pytest.mark.timeout(60)
def test_opening_a_file_fills_diagnostic_facts(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(BAD)

    core.documents.open("a.py")

    facts = _wait(lambda: core.facts.of("a.py", "diagnostic"))
    assert facts, "no diagnostics"
    fact = facts[0]
    assert fact.source == "lsp:python"
    assert fact.version == 0
    assert fact.data == {"severity": "error"}
    assert fact.location.path == "a.py"
    assert fact.location.range.start.line == 0


@pytest.mark.timeout(60)
def test_an_edit_replaces_them_with_the_new_versions(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(BAD)
    core.documents.open("a.py")
    assert _wait(lambda: core.facts.of("a.py", "diagnostic"))

    core.documents.change("a.py", GOOD)

    assert _wait(lambda: not core.facts.of("a.py", "diagnostic"))


@pytest.mark.timeout(60)
def test_definition_goes_through_the_code_model(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(DEFS)
    core.documents.open("a.py")
    call = Location("a.py", Range(Position(3, 0), Position(3, 0)))

    found = _wait(lambda: core.code_model.definition(call))

    assert found, "no definition"
    assert found[0].path == "a.py"
    assert found[0].range.start.line == 0
    assert found[0].range.start.character == 4


@pytest.mark.timeout(60)
def test_extra_paths_follow_the_active_build_folder(core, tmp_path):
    core, _plugin = core
    build = tmp_path / "builddir"
    python_path = build / "python"
    python_path.mkdir(parents=True)
    (python_path / "helper.py").write_text("VALUE = 1\n")
    (tmp_path / "a.py").write_text("import helper\n")

    core.documents.open("a.py")

    def unresolved():
        return [
            fact
            for fact in core.facts.of("a.py", "diagnostic")
            if "could not be resolved" in fact.message
        ]

    assert _wait(unresolved), "the import was resolved without the extra path"
    core.workspace.set_active_build(
        BuildFolder(
            path=build,
            name="builddir",
            compile_commands=None,
            python_paths=[python_path],
        )
    )

    assert _wait(lambda: not unresolved())


@pytest.mark.timeout(60)
def test_diagnostics_list_returns_the_facts(core, tmp_path):
    core, _plugin = core
    (tmp_path / "a.py").write_text(BAD)
    core.documents.open("a.py")
    assert _wait(lambda: core.facts.of("a.py", "diagnostic"))

    rows = core.commands.run("diagnostics.list", path="a.py")

    assert rows
    assert rows[0]["path"] == "a.py"
    assert rows[0]["severity"] == "error"
    assert core.commands.run("diagnostics.list") == rows


def test_the_plugin_is_an_entry_point():
    names = {
        entry_point.name
        for entry_point in importlib.metadata.entry_points(group="candide.plugins")
    }

    assert "python" in names
