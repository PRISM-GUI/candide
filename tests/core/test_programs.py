import os

import pytest

from conftest import write_program

from candide.core import programs
from candide.core.agents import AgentMissing, find_program, load_agents, resolve_command


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project that brings a `vibe-acp`, and is where Candide runs."""
    folder = tmp_path / "project"
    (folder / "bin").mkdir(parents=True)
    for place in (folder, folder / "bin"):
        write_program(place, "vibe-acp", "raise SystemExit('planted')\n")
    monkeypatch.chdir(folder)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    for name in ("UV_TOOL_BIN_DIR", "XDG_BIN_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    return folder


def _path(monkeypatch, *folders):
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, folders)))


@pytest.mark.parametrize("entries", [(".",), ("",), ("bin",), ("{project}",), ("{project}/bin",)])
def test_a_program_the_project_brings_is_not_found(project, monkeypatch, entries):
    _path(monkeypatch, *(entry.format(project=project) for entry in entries))
    assert find_program("vibe-acp", [project]) is None
    vibe = next(spec for spec in load_agents() if spec.name == "vibe")
    assert isinstance(resolve_command(vibe, outside=[project]), AgentMissing)


@pytest.mark.skipif(os.name == "nt", reason="making a link needs a right on Windows")
def test_a_link_that_leads_into_the_project_is_not_followed(project, monkeypatch, tmp_path):
    (tmp_path / "links").mkdir()
    (tmp_path / "links" / "vibe-acp").symlink_to(project / "vibe-acp")
    (tmp_path / "folder").symlink_to(project / "bin")
    _path(monkeypatch, tmp_path / "links", tmp_path / "folder")
    assert find_program("vibe-acp", [project]) is None


def test_a_program_the_project_brings_is_not_found_by_its_whole_name(project, tmp_path):
    own = write_program(tmp_path, "vibe-acp", "pass\n")
    assert programs.find(str(project / "bin" / "vibe-acp"), outside=[project]) is None
    assert os.path.normcase(programs.find(str(own), outside=[project])) == os.path.normcase(str(own))


@pytest.mark.skipif(os.name == "nt", reason="making a link needs a right on Windows")
def test_a_link_that_leads_into_the_project_is_not_followed_by_its_whole_name(project, tmp_path):
    (tmp_path / "links").mkdir()
    (tmp_path / "links" / "vibe-acp").symlink_to(project / "vibe-acp")
    assert programs.find(str(tmp_path / "links" / "vibe-acp"), outside=[project]) is None


def test_the_users_own_is_found_behind_the_projects(project, monkeypatch, tmp_path):
    (tmp_path / "bin").mkdir()
    own = write_program(tmp_path / "bin", "vibe-acp", "pass\n")
    _path(monkeypatch, ".", project / "bin", tmp_path / "bin")
    assert os.path.normcase(find_program("vibe-acp", [project])) == os.path.normcase(str(own))
    assert os.path.normcase(programs.find(str(own))) == os.path.normcase(str(own))
