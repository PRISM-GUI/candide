import pytest

from candide.core.core import open_workspace
from candide.core.new_project import NewProjectError
from candide.core.project_update import Updated
from candide.core.setup import Check
from candide.core.trust import Trust
from candide.plugins import project_setup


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
