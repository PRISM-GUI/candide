"""The Python panel. A shell script stands for the environment's Python: its pip makes and removes the folders pip would."""

import pathlib
import subprocess
import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.python_env import installation
from candide.core.trust import Trust

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands for Python")

_PYTHON = """#!/bin/sh
site=$(dirname "$0")/../lib/python3.14/site-packages
echo "$@" >> "$(dirname "$0")/asked"
make() { mkdir -p "$site/$1-$2.dist-info"; printf 'Metadata-Version: 2.1\\nName: %s\\nVersion: %s\\n' "$1" "$2" > "$site/$1-$2.dist-info/METADATA"; }
case "$*" in
  *"list --outdated"*) echo '[{"name": "flask", "version": "1", "latest_version": "3"}]';;
  *"install --upgrade flask"*) rm -r "$site/flask-1.dist-info"; make flask 3;;
  *"install nope") echo "ERROR: No matching distribution found for nope"; exit 1;;
  *"install numpy>=2") make numpy 2.5;;
  *"uninstall -y numpy") rm -r "$site/numpy-2.5.dist-info";;
  *"install flask") make flask 1;;
esac
"""


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.python_packages.uv_program", lambda: None)
    folder = tmp_path / ".venv" / "bin"
    folder.mkdir(parents=True)
    (folder.parent / "pyvenv.cfg").write_text("version = 3.14.0\n")
    (folder / "python").write_text(_PYTHON)
    (folder / "python").chmod(0o755)
    (tmp_path / "requirements.txt").write_text("flask\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _rows(window):
    return [cells[:2] for cells in window.pk_source._cells]


def test_a_package_is_added_updated_and_removed(window, tmp_path):
    with prism.headless(window, timeout=40) as app:
        app.wait_until(lambda: _rows(window) == [("flask", "missing")], 10)
        assert window.pk_environment.value.startswith("3.14.0 in .venv") and not window.pk_places.value
        window.pk_name.value = "numpy>=2"
        window.pk_add.value += 1
        app.wait_until(lambda: window.pk_said.value == "numpy>=2 is installed, and in the project's files", 10)
        app.wait_until(lambda: ("numpy", "2.5") in _rows(window), 10)
        assert (tmp_path / "requirements.txt").read_text() == "flask\nnumpy>=2\n"

        window.pk_rows.selection = [1]
        assert window._python._packages._menu()[:2] == ["Update", "Remove"]
        window._post(lambda: window._python._packages._chosen("Remove"))
        app.wait_until(lambda: window.pk_said.value == "numpy is removed", 10)
        app.wait_until(lambda: _rows(window) == [("flask", "missing")], 10)
        assert (tmp_path / "requirements.txt").read_text() == "flask\n"


def test_a_newer_version(window, tmp_path):
    window.core.commands.run("python.add_package", package="flask")
    with prism.headless(window, timeout=40) as app:
        app.wait_until(lambda: _rows(window) == [("flask", "1")], 10)
        window.pk_newer.value += 1
        app.wait_until(lambda: window.pk_said.value == "1 have a newer version", 10)
        assert window.pk_source.cell_text(0, 2) == "3"
        window.pk_rows.selection = [0]
        app.wait_until(lambda: window.pk_rows.selection == [0])
        assert window._python._packages._menu()[0] == "Update to 3"
        window._post(lambda: window._python._packages._chosen("Update to 3"))
        app.wait_until(lambda: window.pk_said.value == "flask is at 3", 10)
        app.wait_until(lambda: _rows(window) == [("flask", "3")] and window.pk_source.cell_text(0, 2) == "", 10)


def test_what_does_not_install_is_said_and_not_written(window, tmp_path):
    with prism.headless(window, timeout=40) as app:
        for typed, said in (("nope", "nope is not installed: ERROR: No matching"), ("-r /etc/passwd", "'-r /etc/passwd' is not a package")):
            window.pk_name.value = typed
            window._post(window._python._packages._add)
            app.wait_until(lambda: window.pk_said.value.startswith(said), 10)
    assert (tmp_path / "requirements.txt").read_text() == "flask\n"
    assert "passwd" not in (tmp_path / ".venv/bin/asked").read_text()


def test_the_command_lists_them_for_an_agent(window):
    assert window.core.commands.run("python.packages") == [
        {"name": "flask", "version": "", "summary": "", "asked": ("requirements.txt",), "needed_by": ()}
    ]


def test_an_agent_asks_before_a_program_of_the_project_runs(window):
    asks = {info.name: info.needs_approval({}) for info in window.core.commands.list() if info.name.startswith("python.")}
    assert asks == {
        "python.environment": False, "python.packages": False, "python.create_environment": True, "python.choose_environment": True, "python.outdated_packages": True,
        "python.add_package": True, "python.remove_package": True, "python.update_package": True,
    }


def test_nothing_runs_in_a_folder_not_trusted(window, monkeypatch, tmp_path):
    monkeypatch.setattr(Trust, "trusts", lambda self, root: False)
    for name in ("add", "remove", "update"):
        with pytest.raises(ValueError, match="trust"):
            window.core.commands.run(f"python.{name}_package", package="flask")
    with pytest.raises(ValueError, match="trust"):
        window.core.commands.run("python.outdated_packages")
    assert not (tmp_path / ".venv/bin/asked").exists()


def test_a_pip_of_the_project_never_runs(tmp_path):
    """With the real Python: `-m pip` looks in the folder it runs in first."""
    (tmp_path / "pip.py").write_text("print('the pip of the project')\n")
    run = subprocess.run(installation(pathlib.Path(sys.executable), "--help", uv=None), cwd=tmp_path, capture_output=True, text=True)
    assert "the pip of the project" not in run.stdout + run.stderr


def test_another_environment_is_chosen(window, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.python_choice._shared", lambda: [])
    other = tmp_path / "env312" / "bin"
    other.mkdir(parents=True)
    (other.parent / "pyvenv.cfg").write_text("version = 3.12.0\n")
    (other / "python").touch()
    with prism.headless(window, timeout=40) as app:
        window.pk_choose.value += 1
        app.wait_until(lambda: window.quick_open.open, 5)
        labels = [label for label, _act in window._quick.choices]
        assert labels[:2] == ["Python 3.14.0   .venv", "Python 3.12.0   env312"]
        window._post(window._quick.choices[1][1])
        app.wait_until(lambda: window.py_state.text == "Python 3.12.0", 10)
        app.wait_until(lambda: window.pk_environment.value == "3.12.0 in env312", 10)
        assert window.core.commands.run("python.environment")["others"] == [str(tmp_path / ".venv")]
        window._post(window._python.choose)
        app.wait_until(lambda: window._quick.choices[0][0] == "The one in the project's folder", 5)
        window._post(window._quick.choices[0][1])
        app.wait_until(lambda: window.py_state.text == "Python 3.14.0", 10)
