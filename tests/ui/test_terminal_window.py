import pathlib

from candide.ui.terminal_window import free_name, project_environment


def test_a_name_already_used_gets_a_number():
    assert free_name("bash", []) == "bash"
    assert free_name("bash", ["bash", "bash 3"]) == "bash 2"


def test_the_projects_environment_is_active(tmp_path):
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "pyvenv.cfg").touch()
    python = tmp_path / ".venv" / "bin" / "python"
    python.touch()
    environment = project_environment(python, {"PATH": "/usr/bin"})
    assert environment == {"VIRTUAL_ENV": str(tmp_path / ".venv"), "PATH": f"{python.parent}:/usr/bin"}


def test_a_python_outside_any_environment_changes_nothing():
    assert project_environment(pathlib.Path("/usr/bin/python3"), {"PATH": "/usr/bin"}) == {}
