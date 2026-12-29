import os
import pathlib

from candide.core.python_choice import activated
from candide.ui.terminal_window import free_name, paste_preview


def test_a_name_already_used_gets_a_number():
    assert free_name("bash", []) == "bash"
    assert free_name("bash", ["bash", "bash 3"]) == "bash 2"


def test_the_projects_environment_is_active(tmp_path):
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "pyvenv.cfg").touch()
    python = tmp_path / ".venv" / "bin" / "python"
    python.touch()
    environment = activated(python, {"PATH": "/usr/bin"})
    assert environment == {"VIRTUAL_ENV": str(tmp_path / ".venv"), "PATH": f"{python.parent}{os.pathsep}/usr/bin"}


def test_a_python_outside_any_environment_changes_nothing():
    assert activated(pathlib.Path("/usr/bin/python3"), {"PATH": "/usr/bin"}) == {}


def test_the_paste_question_hides_nothing_silently():
    assert paste_preview("ls\n\x1b[8mrm -r x\r") == "ls\n\\x1b[8mrm -r x"
    shown = paste_preview("\n".join(f"line {i}" for i in range(20)) + "\nrm -r x\n").splitlines()
    assert shown[0] == "line 0" and shown[-1] == "rm -r x" and "9 lines not shown" in shown[8]
    assert "(500 characters)" in paste_preview("x" * 500)
