"""The module map plugin: uses from imports, kept current, graph.modules."""

import json
import os
import pathlib
import sys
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


def _wait(plugin) -> None:
    """Until the first scan, begun by `activate`, is over and told: the worker takes its jobs in order."""
    done = threading.Event()
    plugin._jobs.put(done.set)
    assert done.wait(10), "the first scan is not over"


def _told(told: list, count: int) -> None:
    """Bounded wait until an already-subscribed observer was told `count` times."""
    deadline = time.monotonic() + 10
    while len(told) < count:
        assert time.monotonic() < deadline, f"expected {count} notifications, got {len(told)}"
        time.sleep(0.01)


@pytest.mark.timeout(60)
def test_a_scan_records_python_uses(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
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
    _wait(core.module_map)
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
    _wait(core.module_map)
    assert core.module_map.uses() == []


@pytest.mark.timeout(60)
def test_edits_and_deletes_keep_the_uses_current(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    told = []
    core.module_map.observe(lambda: told.append(None))

    (tmp_path / "src/p/a.py").write_text("x = 1\n", encoding="utf-8")
    for observer in list(core.workspace._observers):
        observer({"src/p/a.py"})
    _told(told, 1)  # the rescan runs on the plugin's worker thread
    assert core.module_map.uses() == []

    (tmp_path / "src/p/a.py").unlink()
    for observer in list(core.workspace._observers):
        observer({"src/p/a.py"})
    _told(told, 2)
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
    _wait(core.module_map)  # first scan knows no build: no include dirs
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
    _told(told, 1)  # the rescan runs on the plugin's worker thread
    assert ("main.cpp", "include/x/y.hpp") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_include_dirs_keep_the_per_entry_order(tmp_path):
    _write(tmp_path, "a/config.h", "")
    _write(tmp_path, "a/x.cpp", "#include <config.h>\n")
    _write(tmp_path, "b/config.h", "")
    _write(tmp_path, "b/y.cpp", "#include <config.h>\n")
    _write(tmp_path, "c/z.hpp", "#include <config.h>\n")
    commands = tmp_path / "builddir" / "compile_commands.json"
    commands.parent.mkdir()
    commands.write_text(
        json.dumps(
            [
                {"directory": str(tmp_path), "file": "b/y.cpp", "arguments": ["cc", "-Ib", "-c", "b/y.cpp"]},
                {"directory": str(tmp_path), "file": "a/x.cpp", "arguments": ["cc", "-Ia", "-c", "a/x.cpp"]},
            ]
        ),
        encoding="utf-8",
    )
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    told = []
    core.module_map.observe(lambda: told.append(None))
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", commands, []))
    _told(told, 1)  # the rescan runs on the plugin's worker thread
    assert ("a/x.cpp", "a/config.h") in core.module_map.uses()
    assert ("b/y.cpp", "b/config.h") in core.module_map.uses()
    assert ("c/z.hpp", "b/config.h") in core.module_map.uses()  # header: first-seen union


@pytest.mark.timeout(60)
def test_a_new_module_rescans_only_the_file_that_named_it(tmp_path, monkeypatch):
    _write(tmp_path, "a.py", "import b\n")
    _write(tmp_path, "c.py", "import os\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    reads: list[str] = []
    real_read = pathlib.Path.read_text

    def counting(self, *args, **kwargs):
        if self.name in ("a.py", "c.py"):
            reads.append(self.name)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", counting)
    told = []
    core.module_map.observe(lambda: told.append(None))
    _write(tmp_path, "b.py", "x = 1\n")
    for observer in list(core.workspace._observers):
        observer({"b.py"})
    _told(told, 1)  # the reconcile (rescan included) is done
    assert ("a.py", "b.py") in core.module_map.uses()
    assert "a.py" in reads
    assert "c.py" not in reads  # it only names stdlib modules


@pytest.mark.timeout(60)
def test_a_tcc_file_is_scanned_and_linked(tmp_path):
    _write(tmp_path, "main.cpp", '#include "impl.tcc"\nint main() {}\n')
    _write(tmp_path, "impl.tcc", "template void f() {}\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    assert ("main.cpp", "impl.tcc") in core.module_map.uses()
    view = core.module_map.view("")
    assert [node.path for node in view.nodes if node.kind == "file"] == ["impl.tcc", "main.cpp"]


@pytest.mark.timeout(60)
def test_a_new_header_rescans_the_file_that_includes_it(tmp_path):
    _write(tmp_path, "main.cpp", '#include "util.hpp"\nint main() {}\n')
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    assert core.module_map.uses() == []
    _write(tmp_path, "util.hpp", "#pragma once\n")
    for observer in list(core.workspace._observers):
        observer({"util.hpp"})
    deadline = time.monotonic() + 10
    while ("main.cpp", "util.hpp") not in core.module_map.uses():
        assert time.monotonic() < deadline, "the new header was never linked"
        time.sleep(0.01)


@pytest.mark.timeout(60)
def test_graph_modules_reports_the_view(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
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
def test_graph_modules_normalises_the_folder(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    result = core.commands.run("graph.modules", folder="src/p/")
    assert result["folder"] == "src/p"


@pytest.mark.timeout(60)
def test_the_view_lists_only_code_files(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    _write(tmp_path, "README.md", "# a\n")
    _write(tmp_path, "LICENSE", "MIT\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    view = core.module_map.view("")
    assert [node.path for node in view.nodes] == ["src"]
    assert view.nodes[0].files == 2


@pytest.mark.timeout(60)
def test_scanning_a_file_without_uses_changes_nothing(tmp_path):
    _write(tmp_path, "a.py", "x = 1\n")
    core = _core(tmp_path)
    fired: list[str] = []
    core.facts.observe(fired.append)
    module_map.activate(core)
    _wait(core.module_map)
    assert fired == []


@pytest.mark.timeout(60)
def test_stop_returns_quickly_and_writes_nothing_after(tmp_path, monkeypatch):
    for i in range(200):
        _write(tmp_path, f"m{i:03d}.py", "x = 1\n")
    real_read = pathlib.Path.read_text

    def slow_read(self, *args, **kwargs):
        time.sleep(0.02)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", slow_read)
    core = _core(tmp_path)
    module_map.activate(core)
    started = time.monotonic()
    core.module_map.stop()
    assert time.monotonic() - started < 1.0
    count = len(core.module_map.uses())
    time.sleep(0.3)
    assert len(core.module_map.uses()) == count


@pytest.mark.timeout(60)
def test_stop_waits_for_an_in_flight_write_to_end(tmp_path, monkeypatch):
    _write(tmp_path, "a.py", "import b\n")
    _write(tmp_path, "b.py", "x = 1\n")
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    gate = threading.Event()
    entered = threading.Event()
    real_read = pathlib.Path.read_text

    def gated(self, *args, **kwargs):
        if self.name == "a.py":
            entered.set()
            gate.wait(10)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", gated)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    threading.Thread(
        target=lambda: [observer({"a.py"}) for observer in list(core.workspace._observers)]
    ).start()
    assert entered.wait(10)  # _changed is blocked inside _scan_file, holding the lock
    stopped = threading.Event()
    thread = threading.Thread(target=lambda: (plugin.stop(), stopped.set()))
    thread.start()
    time.sleep(0.2)
    assert not stopped.is_set()  # the in-flight write must end before stop returns
    gate.set()
    assert stopped.wait(10)
    thread.join(10)
    count = len(plugin.uses())
    time.sleep(0.3)
    assert len(plugin.uses()) == count


@pytest.mark.timeout(60)
def test_a_job_queued_after_stop_is_ignored(tmp_path, monkeypatch):
    _write(tmp_path, "a.py", "x = 1\n")
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    plugin.stop()
    reads: list[str] = []
    real_read = pathlib.Path.read_text

    def counting(self, *args, **kwargs):
        reads.append(self.name)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", counting)
    ran: list = []
    plugin._put(ran.append)  # queued after stop
    plugin._changed({"a.py"})  # a watcher batch arriving after stop
    time.sleep(0.2)  # had the worker anything to do, it would have done it by now
    assert ran == []
    assert reads == []
    assert plugin._jobs.empty()  # refused at the door, not merely skipped by a dead worker


@pytest.mark.timeout(60)
def test_a_broken_compile_commands_entry_is_skipped(tmp_path):
    _write(tmp_path, "x.c", "#include <y/z.hpp>\n")
    _write(tmp_path, "inc/y/z.hpp", "")
    commands = tmp_path / "builddir" / "compile_commands.json"
    commands.parent.mkdir()
    commands.write_text(
        json.dumps(
            [
                {"directory": str(tmp_path), "command": "cc -Iinc -c 'unbalanced x.c"},
                {"directory": str(tmp_path), "arguments": ["cc", "-Iinc", "-c", "x.c"]},
            ]
        ),
        encoding="utf-8",
    )
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    told = []
    plugin.observe(lambda: told.append(None))
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", commands, []))
    _told(told, 1)  # the rescan runs on the plugin's worker thread
    assert ("x.c", "inc/y/z.hpp") in plugin.uses()


@pytest.mark.timeout(60)
def test_a_bad_file_does_not_kill_the_scan(tmp_path, monkeypatch):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    _write(tmp_path, "bad.py", "import p.b\n")
    real_uses = module_map.python_uses

    def broken(path, text, roots, exists, unresolved=None):
        if path == "bad.py":
            raise ValueError("boom")
        return real_uses(path, text, roots, exists, unresolved)

    monkeypatch.setattr(module_map, "python_uses", broken)
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    assert not core.module_map.partial
    assert ("src/p/a.py", "src/p/b.py") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_include_dirs_are_read_once_per_build_change(tmp_path, monkeypatch):
    _write(tmp_path, "a.cpp", "#include <x/y.hpp>\n")
    _write(tmp_path, "b.cpp", "#include <x/y.hpp>\n")
    _write(tmp_path, "include/x/y.hpp", "")
    commands = tmp_path / "builddir" / "compile_commands.json"
    commands.parent.mkdir()
    commands.write_text(
        json.dumps([{"directory": str(tmp_path), "command": "cc -Iinclude a.cpp b.cpp"}])
    )
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    reads: list[str] = []
    real_read = pathlib.Path.read_text

    def counting(self, *args, **kwargs):
        if self.name == "compile_commands.json":
            reads.append(str(self))
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", counting)
    told = []
    core.module_map.observe(lambda: told.append(None))
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", commands, []))
    _told(told, 1)  # the rescan runs on the plugin's worker thread
    assert len(reads) == 1
    assert ("a.cpp", "include/x/y.hpp") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_compile_commands_arguments_are_supported(tmp_path):
    _write(tmp_path, "x.c", "#include <y/z.hpp>\n")
    _write(tmp_path, "inc/y/z.hpp", "")
    commands = tmp_path / "builddir" / "compile_commands.json"
    commands.parent.mkdir()
    commands.write_text(
        json.dumps([{"directory": str(tmp_path), "arguments": ["cc", "-Iinc", "-c", "x.c"]}])
    )
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    assert ("x.c", "inc/y/z.hpp") not in core.module_map.uses()
    told = []
    core.module_map.observe(lambda: told.append(None))
    core.workspace.set_active_build(BuildFolder(tmp_path / "builddir", "builddir", commands, []))
    _told(told, 1)  # the rescan runs on the plugin's worker thread
    assert ("x.c", "inc/y/z.hpp") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_saving_a_non_code_file_fires_no_observer(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    _write(tmp_path, "README.md", "# a\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    told = []
    core.module_map.observe(lambda: told.append(None))
    (tmp_path / "README.md").write_text("# b\n", encoding="utf-8")
    for observer in list(core.workspace._observers):
        observer({"README.md"})
    time.sleep(0.2)  # had the worker anything to say, it would have said it by now
    assert told == []
    assert ("src/p/a.py", "src/p/b.py") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_renaming_a_folder_keeps_the_uses_current(tmp_path):
    _write(tmp_path, "core/a.py", "from . import b\n")
    _write(tmp_path, "core/b.py", "y = 2\n")
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    assert ("core/a.py", "core/b.py") in plugin.uses()
    (tmp_path / "core").rename(tmp_path / "engine")
    told = []
    plugin.observe(lambda: told.append(None))
    for observer in list(core.workspace._observers):
        observer({"engine"})  # the watcher only knows the new folder path
    _told(told, 1)
    uses = plugin.uses()
    assert ("engine/a.py", "engine/b.py") in uses
    assert not any(path.startswith("core/") for path, _ in uses)


@pytest.mark.timeout(60)
def test_set_active_build_returns_at_once_and_rescans_on_the_worker(tmp_path, monkeypatch):
    _write(tmp_path, "main.cpp", "#include <x/y.hpp>\nint main() {}\n")
    _write(tmp_path, "include/x/y.hpp", "#pragma once\n")
    (tmp_path / "builddir").mkdir()
    (tmp_path / "builddir" / "compile_commands.json").write_text(
        json.dumps([{"directory": str(tmp_path), "command": "cc -Iinclude main.cpp"}]),
        encoding="utf-8",
    )
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    gate = threading.Event()
    real_read = pathlib.Path.read_text

    def gated(self, *args, **kwargs):
        if self.name == "main.cpp":
            gate.wait(2)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", gated)
    told = []
    plugin.observe(lambda: told.append(None))
    started = time.monotonic()
    core.workspace.set_active_build(
        BuildFolder(tmp_path / "builddir", "builddir", tmp_path / "builddir" / "compile_commands.json", [])
    )
    assert time.monotonic() - started < 0.5  # the rescan must not run on this thread
    assert told == []  # the worker is still inside the gated read
    gate.set()
    _told(told, 1)
    assert ("main.cpp", "include/x/y.hpp") in plugin.uses()


def test_a_build_switch_during_a_scan_does_not_wait_for_the_scan(tmp_path, monkeypatch):
    _write(tmp_path, "main.cpp", "#include <x/y.hpp>\nint main() {}\n")
    _write(tmp_path, "include/x/y.hpp", "#pragma once\n")
    (tmp_path / "builddir").mkdir()
    (tmp_path / "builddir" / "compile_commands.json").write_text(
        json.dumps([{"directory": str(tmp_path), "command": "cc -Iinclude main.cpp"}]),
        encoding="utf-8",
    )
    build = BuildFolder(tmp_path / "builddir", "builddir", tmp_path / "builddir" / "compile_commands.json", [])
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    gate = threading.Event()
    entered = threading.Event()
    real_read = pathlib.Path.read_text

    def gated(self, *args, **kwargs):
        if self.name == "main.cpp":
            entered.set()
            gate.wait(2)
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", gated)
    told = []
    plugin.observe(lambda: told.append(None))
    core.workspace.set_active_build(build)
    assert entered.wait(2)  # the worker is inside a scan
    started = time.monotonic()
    core.workspace.set_active_build(None)
    assert time.monotonic() - started < 0.5  # the UI thread must not wait for that scan
    gate.set()
    _told(told, 2)


@pytest.mark.timeout(60)
def test_unresolved_includes_do_not_stat_per_include_folder(tmp_path, monkeypatch):
    _write(tmp_path, "main.cpp", "#include <nope/missing.hpp>\n")
    for name in ("incA", "incB", "incC"):
        (tmp_path / name).mkdir()
    (tmp_path / "builddir").mkdir()
    (tmp_path / "builddir" / "compile_commands.json").write_text(
        json.dumps(
            [{"directory": str(tmp_path), "command": "cc -IincA -IincB -IincC main.cpp"}]
        ),
        encoding="utf-8",
    )
    core = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    _wait(plugin)
    stats: list[str] = []
    real_is_file = pathlib.Path.is_file

    def counting(self):
        if self.name == "missing.hpp":
            stats.append(str(self))
        return real_is_file(self)

    monkeypatch.setattr(pathlib.Path, "is_file", counting)
    told = []
    plugin.observe(lambda: told.append(None))
    core.workspace.set_active_build(
        BuildFolder(tmp_path / "builddir", "builddir", tmp_path / "builddir" / "compile_commands.json", [])
    )
    _told(told, 1)
    assert stats == []  # the pass resolves includes by set lookup, not per-folder stats


@pytest.mark.timeout(60)
def test_a_new_package_rescans_the_file_that_imports_it(tmp_path):
    _write(tmp_path, "a.py", "import pkg\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    told = []
    core.module_map.observe(lambda: told.append(None))
    _write(tmp_path, "pkg/__init__.py", "x = 1\n")
    for observer in list(core.workspace._observers):
        observer({"pkg"})
    _told(told, 1)
    assert ("a.py", "pkg/__init__.py") in core.module_map.uses()


@pytest.mark.timeout(60)
def test_a_file_deleted_before_a_build_change_loses_its_uses(tmp_path):
    _write(tmp_path, "a.cpp", '#include "b.hpp"\n')
    _write(tmp_path, "b.hpp", "#pragma once\n")
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    assert ("a.cpp", "b.hpp") in core.module_map.uses()
    told = []
    core.module_map.observe(lambda: told.append(None))
    (tmp_path / "a.cpp").unlink()  # the watcher has not told the plugin yet
    core.workspace.set_active_build(None)
    _told(told, 1)
    assert ("a.cpp", "b.hpp") not in core.module_map.uses()


def _with_build(tmp_path, folders: dict[str, str]) -> BuildFolder:
    """A build whose compile commands give each file its include folder."""
    commands = [
        {"directory": str(tmp_path), "file": file, "arguments": ["c++", f"-I{folder}", "-c", file]}
        for file, folder in folders.items()
    ]
    path = tmp_path / "compile_commands.json"
    path.write_text(json.dumps(commands), encoding="utf-8")
    return BuildFolder(tmp_path / "build", "build", path, [])


@pytest.mark.timeout(60)
def test_a_build_told_again_reads_only_the_files_it_changes_something_for(tmp_path, monkeypatch):
    for path in ("one/x.hpp", "two/x.hpp"):
        _write(tmp_path, path, "")
    for path in ("a.cpp", "b.cpp"):
        _write(tmp_path, path, "#include <x.hpp>\n")
    core = _core(tmp_path)
    core.workspace.active_build = _with_build(tmp_path, {"a.cpp": "one", "b.cpp": "one"})
    module_map.activate(core)
    _wait(core.module_map)
    read = []
    real = pathlib.Path.read_text
    monkeypatch.setattr(pathlib.Path, "read_text", lambda self, *a, **k: read.append(self.name) or real(self, *a, **k))
    told: list = []
    core.module_map.observe(lambda: told.append(None))
    core.workspace.set_active_build(core.workspace.active_build)
    _told(told, 1)  # else it reads the file that is written over next
    core.workspace.set_active_build(_with_build(tmp_path, {"a.cpp": "one", "b.cpp": "two"}))
    _told(told, 2)
    assert "a.cpp" not in read and "b.cpp" in read
    assert ("b.cpp", "two/x.hpp") in core.module_map.uses()
    core.module_map.stop()


@pytest.mark.timeout(60)
def test_a_scan_stores_many_files_at_once(tmp_path, monkeypatch):
    for i in range(300):
        _write(tmp_path, f"m{i}.py", "import m0\n")
    core = _core(tmp_path)
    stored = []
    real = core.facts.replace_files
    monkeypatch.setattr(core.facts, "replace_files", lambda source, files: stored.append(len(files)) or real(source, files))
    module_map.activate(core)
    _wait(core.module_map)
    assert len(core.module_map.uses()) == 299 and len(stored) <= 3
    core.module_map.stop()


@pytest.mark.skipif(sys.platform != "linux", reason="only there may a name be no text")
@pytest.mark.timeout(60)
def test_a_file_whose_name_is_no_text_is_left_out(tmp_path):
    _write(tmp_path, "c.h", "")
    _write(tmp_path, "a.cpp", '#include "c.h"\n')
    with open(os.fsencode(tmp_path) + b"/b\xe9.h", "w"):
        pass
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    assert core.module_map.uses() == [("a.cpp", "c.h")]
    core.module_map.stop()


@pytest.mark.timeout(60)
def test_a_header_found_by_a_build_change_is_linked(tmp_path):
    _write(tmp_path, "a.cpp", '#include "new.h"\n')
    core = _core(tmp_path)
    module_map.activate(core)
    _wait(core.module_map)
    told: list = []
    core.module_map.observe(lambda: told.append(None))
    _write(tmp_path, "new.h", "")
    core.workspace.set_active_build(None)
    _told(told, 1)
    assert core.module_map.uses() == [("a.cpp", "new.h")]
    core.module_map.stop()


@pytest.mark.timeout(60)
def test_a_worktrees_files_are_read_when_first_asked_for(tmp_path):
    _write(tmp_path, "src/p/a.py", "import p.b\n")
    _write(tmp_path, "src/p/b.py", "y = 2\n")
    core = _core(tmp_path)
    core.host = _core(tmp_path)
    module_map.activate(core)
    plugin = core.module_map
    plugin._changed({"src/p/a.py"})
    plugin._build_changed(None)
    assert plugin._thread is None and core.facts.of("src/p/a.py", "uses") == []
    answer = core.commands.run("graph.modules", folder="src/p")
    assert not answer["partial"]
    assert answer["links"] == [{"from": 0, "to": 1, "weight": 1}]
    plugin.stop()
    core.close()
    core.host.close()


@pytest.mark.timeout(60)
def test_one_never_asked_stops_and_starts_no_more(tmp_path):
    core = _core(tmp_path)
    core.host = _core(tmp_path)
    stop = module_map.activate(core)
    stop()
    assert core.commands.run("graph.modules")["partial"] and core.module_map._thread is None
    core.close()
    core.host.close()


@pytest.mark.timeout(60)
def test_graph_uses_says_where_one_part_uses_another(tmp_path):
    _write(tmp_path, "src/p/core/a.py", "def made(): pass\n")
    _write(tmp_path, "src/p/ui/b.py", "from p.core.a import made\n\nmade()\n")
    _write(tmp_path, "src/p/ui/c.py", "x = 1\n")
    core = _core(tmp_path)
    module_map.activate(core)
    told = core.commands.run("graph.uses", user="src/p/ui/", used="src/p/core")
    assert [(use["path"], use["line"], use["text"], use["target"]) for use in told["uses"]] == [
        ("src/p/ui/b.py", 1, "from p.core.a import made", "src/p/core/a.py"),
        ("src/p/ui/b.py", 3, "made()", "src/p/core/a.py"),
    ]
    assert core.commands.run("graph.uses", user="src/p/core", used="src/p/ui")["uses"] == []
