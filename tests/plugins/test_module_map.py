"""The module map plugin: uses from imports, kept current, graph.modules."""

import json
import pathlib
import threading
import time

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins import module_map


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
    )


def _write(root: pathlib.Path, path: str, text: str) -> None:
    full = root / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text, encoding="utf-8")


def _wait(plugin, count: int) -> None:
    """Bounded wait until `count` scans have been announced (10 s, then fail)."""
    hits: list = []
    plugin.observe(lambda: hits.append(None))
    deadline = time.monotonic() + 10
    while len(hits) < count:
        assert time.monotonic() < deadline, f"expected {count} scans, got {len(hits)}"
        time.sleep(0.01)


@pytest.mark.timeout(60)
def test_a_scan_records_python_uses(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map, 1)
    assert not core.module_map.partial
    assert ("src/p/a.py", "src/p/b.py") in core.module_map.uses()
    (fact,) = core.facts.of("src/p/a.py", "uses")
    assert fact.source == "imports"
    assert fact.location.range.start.line == 0


@pytest.mark.timeout(60)
def test_the_scan_runs_off_the_calling_thread(tmp_path, monkeypatch):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    gate = threading.Event()
    entered = threading.Event()
    real_read = pathlib.Path.read_text

    def gated(self, *args, **kwargs):
        entered.set()
        gate.wait(10)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", gated)
    module_map.activate(core)
    assert entered.wait(10)  # the worker, not this thread, is reading
    assert core.module_map.partial  # still True while the gate holds the read
    gate.set()
    _wait(core.module_map, 1)
    assert not core.module_map.partial


@pytest.mark.timeout(60)
def test_venv_and_build_folders_yield_no_uses(tmp_path):
    _write(tmp_path, ".venv/pyvenv.cfg", "home = /usr/bin\n")
    _write(tmp_path, ".venv/v.py", "import v2\n")
    _write(tmp_path, ".venv/v2.py", "z = 1\n")
    (tmp_path / "build-debug" / "meson-info").mkdir(parents=True)
    _write(tmp_path, "build-debug/b.py", "import b2\n")
    _write(tmp_path, "build-debug/b2.py", "z = 1\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map, 1)
    assert core.module_map.uses() == []


@pytest.mark.timeout(60)
def test_edits_and_deletes_keep_the_uses_current(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map, 1)
    told = []
    core.module_map.observe(lambda: told.append(None))

    (tmp_path / "src/p/a.py").write_text("x = 1\n", encoding="utf-8")
    for observer in list(core.workspace._observers):
        observer({"src/p/a.py"})
    assert core.module_map.uses() == []
    assert len(told) == 1

    (tmp_path / "src/p/a.py").unlink()
    for observer in list(core.workspace._observers):
        observer({"src/p/a.py"})
    assert core.module_map.uses() == []
    assert len(told) == 2


@pytest.mark.timeout(60)
def test_include_dirs_come_from_the_active_build(tmp_path):
    _write(tmp_path, "main.cpp", "#include <x/y.hpp>\nint main() {}\n")
    _write(tmp_path, "include/x/y.hpp", "#pragma once\n")
    (tmp_path / "builddir").mkdir()
    (tmp_path / "builddir" / "compile_commands.json").write_text(
        json.dumps(
            [{"directory": str(tmp_path), "command": "cc -Iinclude -I../outside main.cpp"}]
        ),
        encoding="utf-8",
    )
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map, 1)  # first scan knows no build: no include dirs
    assert core.module_map.uses() == []
    told = []
    core.module_map.observe(lambda: told.append(None))
    core.workspace.set_active_build(
        BuildFolder(
            tmp_path / "builddir",
            "builddir",
            tmp_path / "builddir" / "compile_commands.json",
            [],
        )
    )
    # the rescan runs on the observer's thread: done before set_active_build returned
    assert told == [None]
    assert ("main.cpp", "include/x/y.hpp") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_graph_modules_reports_the_view(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map, 1)
    result = core.commands.run("graph.modules", folder="src/p")
    assert result == {
        "folder": "src/p",
        "partial": False,
        "nodes": [
            {"path": "src/p/a.py", "kind": "file", "files": 1},
            {"path": "src/p/b.py", "kind": "file", "files": 1},
        ],
        "links": [{"from": 0, "to": 1, "weight": 1}],
    }


@pytest.mark.timeout(60)
def test_scanning_a_file_without_uses_changes_nothing(tmp_path):
    _write(tmp_path, "a.py", "x = 1\n")
    core = _core(tmp_path)
    fired: list[str] = []
    core.facts.observe(fired.append)
    module_map.activate(core)
    _wait(core.module_map, 1)
    assert fired == []
