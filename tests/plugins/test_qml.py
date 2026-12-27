"""Run File on a QML page, with a viewer that is a fake one."""

import json
import sys

import pytest
from conftest import write_program
from plugins.test_fpga import new_core

from candide.core import tools
from candide.core.trust import Trust
from candide.plugins import qml, run

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake programs are scripts")

VIEWER = """import json, pathlib, sys
print(json.dumps([pathlib.Path(__file__).name, *sys.argv[1:]]))
sys.exit("bad" in sys.argv[1])
"""


@pytest.fixture
def core(tmp_path, monkeypatch):
    root = tmp_path / "planets"
    root.mkdir()
    for name in ("Main.qml", "bad.qml"):
        (root / name).write_text("import QtQuick\nItem { }\n")
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(tools, "has", lambda _name: False)
    Trust().trust(root)
    core = new_core(root)
    run.activate(core)
    qml.activate(core)
    yield core
    core.close()


def _shown_by(core):
    return json.loads(core.output.last("run")[1][-1])


def test_a_page_is_shown_by_qt_s_viewer_whatever_its_distribution_calls_it(core, tmp_path):
    assert core.commands.run("run.file", path="Main.qml") == qml._NONE
    write_program(tmp_path / "bin", "qml-qt6", VIEWER)
    core.commands.run("run.file", path="Main.qml")
    assert not core.output.failed("run")
    assert _shown_by(core) == ["qml-qt6", str(core.workspace.root / "Main.qml")]
    core.commands.run("run.file", path="bad.qml")
    assert core.output.failed("run")


def test_the_project_s_own_pyside_comes_first(core, tmp_path):
    write_program(tmp_path / "bin", "qml", VIEWER)
    venv = core.workspace.root / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("")
    write_program(venv / "bin", "python", "")
    core.commands.run("run.file", path="Main.qml")
    assert _shown_by(core)[0] == "qml"
    write_program(venv / "bin", "pyside6-qml", VIEWER)
    core.commands.run("run.file", path="Main.qml")
    assert _shown_by(core)[0] == "pyside6-qml"


def test_a_page_runs_only_in_a_trusted_folder_and_from_the_project(core, tmp_path):
    write_program(tmp_path / "bin", "qml", VIEWER)
    (tmp_path / "other.qml").write_text("")
    assert core.commands.run("run.file", path="../other.qml").endswith("is no file of the project")
    Trust().distrust(core.workspace.root)
    assert "trust the folder first" in core.commands.run("run.file", path="Main.qml")
    assert core.output.last("run") is None
