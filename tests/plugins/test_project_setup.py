import pytest

from candide.core.core import open_workspace
from candide.core.new_project import NewProjectError
from candide.core.project_update import Updated
from candide.core.setup import Check
from candide.core.trust import Trust
from candide.core.download import Release
from candide.plugins import fpga_suite, project_setup


def test_a_plugin_adds_its_own_needs_and_its_mistake_hides_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(project_setup.setup, "checks", lambda *_args, **_said: [Check("Git", "Changes", "/bin/git")])
    core = open_workspace(tmp_path)
    try:
        core.tool_checks += [lambda: 1 / 0, lambda: [Check("yosys", "Builds the FPGA", needed=True)]]
        assert [check.title for check in project_setup.project_checks(core)] == ["yosys", "Git"]
    finally:
        core.close()


def test_a_project_is_updated_from_its_template_when_its_folder_is_trusted(tmp_path, monkeypatch):
    core = open_workspace(tmp_path)
    try:
        project_setup.add_update_command(core)
        with pytest.raises(NewProjectError, match="not trusted"):
            core.commands.run("project.update")
        Trust().trust(tmp_path)
        done = Updated("gh:x/y", "v1", "v2", ("a", "b"), ("b",))
        monkeypatch.setattr(project_setup.project_update, "update", lambda root, trusts: done)
        answer = core.commands.run("project.update")
        assert answer["conflicts"] == ("b",) and answer["said"] == "now at v2, 2 files changed, 1 to settle by hand: b"
        assert project_setup.said_of(Updated("gh:x/y", "v2", "v2", (), ())) == "nothing new since v2"
    finally:
        core.close()


def test_a_language_counts_when_the_project_is_written_in_it(tmp_path):
    for name in ("a.py", "b.py", "conf.yaml", "x.toml", "vendor/c.cpp", "tool.rs"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).touch()
    core = open_workspace(tmp_path)
    try:
        assert project_setup.languages_of(core) == {"python": 2, "rust": 1}
    finally:
        core.close()


def test_tools_are_asked_for_by_what_the_agent_will_do(tmp_path):
    core = open_workspace(tmp_path)
    try:
        project_setup.add_command(core)
        asked = {each["tool"] for each in core.commands.run("project.tools", need="FPGA")}
        assert "Yosys" in asked and "Git" not in asked
        assert "CMake" in {each["tool"] for each in core.commands.run("project.tools", need="cmake")}
        with pytest.raises(ValueError, match="one of: .*fpga"):
            core.commands.run("project.tools", need="knitting")
    finally:
        core.close()


def test_the_language_of_a_design_is_needed_however_few_its_files(tmp_path, monkeypatch):
    for number in range(30):
        (tmp_path / f"a{number}.py").touch()
    (tmp_path / "top.v").write_text("module top; endmodule")
    (tmp_path / "fpga.toml").touch()
    core = open_workspace(tmp_path)
    given = {}
    monkeypatch.setattr(project_setup.setup, "checks", lambda *_args, **said: given.update(said) or [])
    try:
        project_setup.project_checks(core)
        assert given["few"] == set()
    finally:
        core.close()


def test_the_fpga_tools_are_downloaded_once_and_not_again(tmp_path, monkeypatch):
    monkeypatch.setattr(fpga_suite, "suite_dir", lambda: tmp_path / "suite")
    monkeypatch.setattr(fpga_suite.fpga_tools, "latest", lambda: Release("https://a/b.tgz", 1, "0"))
    got = []
    monkeypatch.setattr(fpga_suite.fpga_tools, "install", lambda release, *_more: got.append(release) or (tmp_path / "suite/bin").mkdir(parents=True))
    (tmp_path / "project").mkdir()
    core = open_workspace(tmp_path / "project")
    try:
        fpga_suite.add_command(core)
        assert next(info for info in core.commands.list() if info.name == "fpga.install_tools").mutating
        assert core.commands.run("fpga.install_tools").startswith("installed: ")
        assert core.commands.run("fpga.install_tools").startswith("already there: ") and len(got) == 1
    finally:
        core.close()
