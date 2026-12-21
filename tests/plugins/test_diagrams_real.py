"""diagram.check against the real language servers, through the real plugins: fakes cannot show
what a server really answers to references, definitions and supertypes."""
import json
import time

import pytest

from candide.plugins import cpp_lang, diagrams, module_map, python_lang, symbol_graph
from tests.plugins.test_symbol_graph_real import CPP, PY, _core, needs_basedpyright, needs_clangd

PY_DIAGRAM = """\
classDiagram
  Base <|-- Child
  Child --> helper
  Child --> Nope
  click Base "a.py#Base"
  click Child "a.py#Child"
  click helper "a.py#helper"
  click Nope "a.py#Nope"
"""

CPP_DIAGRAM = """\
flowchart LR
  B[Base] --> H[helper]
  C[Child] --> H
  click B "a.hpp#Base"
  click C "a.hpp#Child"
  click H "a.hpp#helper"
"""

HEADER = "int helper();\n" + CPP.split("\n", 1)[1]
SOURCE = '#include "a.hpp"\nint helper() { return 1; }\n'


@pytest.fixture
def project(tmp_path):
    core = _core(tmp_path)
    plugins = (python_lang, cpp_lang, symbol_graph, module_map, diagrams)
    teardowns = [plugin.activate(core) for plugin in plugins]
    yield core, tmp_path
    core.workspace.stop()
    for teardown in reversed(teardowns):
        if callable(teardown):
            teardown()


def _settled_check(core):
    deadline = time.monotonic() + 60
    while True:
        out = core.commands.run("diagram.check", wait_seconds=5)
        if not out["partial"] or time.monotonic() > deadline:
            return out
        time.sleep(0.5)


def _pairs(items):
    return {(item["from"], item["to"]) for item in items}


@needs_basedpyright
@pytest.mark.timeout(120)
def test_python_class_diagram_checks(project):
    core, root = project
    (root / "a.py").write_text(PY)
    core.documents.open("a.py")

    assert core.commands.run("diagram.show", source=PY_DIAGRAM)["status"] == "ok"
    out = _settled_check(core)

    assert not out["partial"], out
    assert [b["id"] for b in out["broken"]] == ["Nope"], out
    assert out["unknown"] == [], out
    assert _pairs(out["unconfirmed"]) == {("Child", "helper")}, out


@needs_clangd
@pytest.mark.timeout(120)
def test_cpp_flowchart_checks(project):
    core, root = project
    (root / "a.hpp").write_text(HEADER)
    (root / "a.cpp").write_text(SOURCE)
    (root / "compile_commands.json").write_text(
        json.dumps([{"directory": str(root), "command": "c++ -std=c++20 -c a.cpp", "file": "a.cpp"}])
    )
    core.documents.open("a.cpp")
    core.documents.open("a.hpp")

    assert core.commands.run("diagram.show", source=CPP_DIAGRAM)["status"] == "ok"
    out = _settled_check(core)

    assert not out["partial"], out
    assert out["broken"] == [] and out["unknown"] == [], out
    assert _pairs(out["unconfirmed"]) == {("C", "H")}, out


NAME_ONLY_DIAGRAM = "classDiagram\n  Base <|-- Child\n"


@needs_basedpyright
@pytest.mark.timeout(120)
def test_a_class_diagram_without_clicks_resolves_with_no_document_opened(project):
    core, root = project
    (root / "a.py").write_text(PY)

    assert core.commands.run("diagram.show", source=NAME_ONLY_DIAGRAM)["status"] == "ok"
    out = _settled_check(core)

    assert not out["partial"], out
    assert out["broken"] == [] and out["unknown"] == [] and out["unchecked"] == [], out
    assert out["unconfirmed"] == [], out
    assert {r.status for r in core.diagrams.boxes().values()} == {"ok"}
    assert {c.status for c in core.diagrams.arrows().values()} == {"confirmed"}


@needs_basedpyright
@pytest.mark.timeout(120)
def test_a_name_lookup_finds_a_class_in_a_file_that_is_not_the_one_held_open(project):
    core, root = project
    (root / "a.py").write_text("def unrelated():\n    return 1\n")
    (root / "b.py").write_text(PY)

    # basedpyright does not say when it is still scanning the folder: a first check can be too early
    deadline = time.monotonic() + 60
    while True:
        assert core.commands.run("diagram.show", source=NAME_ONLY_DIAGRAM)["status"] == "ok"
        out = _settled_check(core)
        if not out["broken"] or time.monotonic() > deadline:
            break
        time.sleep(0.5)

    assert not out["partial"], out
    assert out["broken"] == [] and out["unknown"] == [] and out["unchecked"] == [], out
    assert {r.status for r in core.diagrams.boxes().values()} == {"ok"}
    assert {c.status for c in core.diagrams.arrows().values()} == {"confirmed"}


@needs_basedpyright
@pytest.mark.timeout(120)
def test_a_file_written_after_the_server_read_the_folder_is_found(project):
    """By git pull or an agent, say."""
    core, root = project
    (root / "a.py").write_text("def unrelated():\n    return 1\n")
    core.workspace.watch()
    assert core.commands.run("diagram.show", source=NAME_ONLY_DIAGRAM)["status"] == "ok"
    assert len(_settled_check(core)["broken"]) == 2
    time.sleep(2)  # the server has read the folder

    (root / "b.py").write_text(PY)

    deadline = time.monotonic() + 30
    while (out := _settled_check(core))["broken"] and time.monotonic() < deadline:
        time.sleep(0.5)
        core.commands.run("diagram.show", source=NAME_ONLY_DIAGRAM)
    assert out["broken"] == [], out
