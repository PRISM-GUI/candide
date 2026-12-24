from candide.core.core import open_workspace
from candide.core.setup import Check
from candide.plugins import project_setup


def test_a_plugin_adds_its_own_needs_and_its_mistake_hides_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(project_setup.setup, "checks", lambda *_args, **_said: [Check("Git", "Changes", "/bin/git")])
    core = open_workspace(tmp_path)
    try:
        core.tool_checks += [lambda: 1 / 0, lambda: [Check("yosys", "Builds the FPGA", needed=True)]]
        assert [check.title for check in project_setup.project_checks(core)] == ["yosys", "Git"]
    finally:
        core.close()
