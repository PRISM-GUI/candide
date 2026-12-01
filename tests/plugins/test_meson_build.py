"""The Meson plugin running Meson for real, on a tiny C project (skipped without meson or cc)."""

import pathlib
import shutil

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import meson

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "c_project"
needs_meson = pytest.mark.skipif(
    not (shutil.which("meson") and shutil.which("ninja") and shutil.which("cc")),
    reason="needs meson, ninja and a C compiler",
)


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    core = Core(
        workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
    )
    core.persist_dir = root / ".candide"
    core.persist_dir.mkdir(exist_ok=True)
    meson.activate(core)
    return core


@pytest.fixture
def project(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    return tmp_path


@needs_meson
@pytest.mark.timeout(120)
def test_setup_creates_and_activates_a_folder(project):
    core = _core(project)
    result = core.commands.run("meson.setup", name="build-debug")
    assert result.exit_code == 0
    assert not result.cancelled
    assert core.commands.run("meson.folders") == ["build-debug"]
    assert core.workspace.active_build.name == "build-debug"


@needs_meson
@pytest.mark.timeout(120)
def test_setup_records_the_machine_files(project):
    core = _core(project)
    machine = core.commands.run("meson.machine_template", name="local")
    assert machine == ".candide/machines/local.ini"
    core.commands.run("meson.setup", name="build-native", native_files=[machine])
    model = core.commands.run("meson.model")
    assert model.native_files == (str(project / machine),)


@needs_meson
@pytest.mark.timeout(180)
def test_the_active_folder_survives_a_restart(project):
    core = _core(project)
    core.commands.run("meson.setup", name="builddir")
    core.commands.run("meson.setup", name="build-release", buildtype="release")
    assert core.commands.run("meson.select", name="builddir") == "builddir"
    assert core.commands.run("meson.select", name="build-release") == "build-release"
    again = _core(project)
    assert again.workspace.active_build.name == "build-release"


def test_the_template_names_only_found_tools(project, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/cc" if name == "cc" else None)
    core = _core(project)
    path = core.commands.run("meson.machine_template", name="only-cc")
    text = (project / path).read_text(encoding="utf-8")
    assert "[binaries]" in text
    assert "c = '/usr/bin/cc'" in text
    assert "cpp" not in text


def test_the_template_keeps_an_existing_file(project):
    core = _core(project)
    path = project / ".candide" / "machines" / "mine.ini"
    path.parent.mkdir(parents=True)
    path.write_text("[binaries]\nc = 'clang'\n", encoding="utf-8")
    core.commands.run("meson.machine_template", name="mine")
    assert path.read_text(encoding="utf-8") == "[binaries]\nc = 'clang'\n"


@needs_meson
@pytest.mark.timeout(120)
def test_setup_streams_its_output(project):
    core = _core(project)
    events = []
    core.output.observe(events.append)
    core.commands.run("meson.setup", name="build-debug")
    kinds = [event.kind for event in events]
    assert kinds[0] == "start" and kinds[-1] == "finish"
    assert "lines" in kinds
    assert events[0].title.startswith("meson setup build-debug")
    assert any("Build targets in project" in line for event in events for line in event.lines)
