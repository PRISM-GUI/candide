import pathlib

import pytest

from candide.core.python_choice import candidates, choose, chosen, folder_of, python_in
from candide.core.python_env import version_of
from candide.core.workspace import environment_python


def _venv(folder, version="3.13.1"):
    (folder / "bin").mkdir(parents=True)
    (folder / "bin" / "python").touch()
    (folder / "pyvenv.cfg").write_text(f"version = {version}\n")
    return folder


def _conda(folder, version="3.12.4"):
    (folder / "bin").mkdir(parents=True)
    (folder / "bin" / "python").touch()
    (folder / "conda-meta").mkdir()
    (folder / "conda-meta" / f"python-{version}-habc_0_cpython.json").touch()
    (folder / "conda-meta" / "python-dateutil-2.9-x.json").touch()
    return folder


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(pathlib.Path, "home", lambda: home)
    monkeypatch.delenv("WORKON_HOME", raising=False)
    return home


def test_the_environments_there_are(tmp_path, home):
    root = tmp_path / "p"
    own, other = _venv(root / ".venv"), _venv(root / "env311")
    shared = _venv(home / ".virtualenvs" / "tools")
    conda = _conda(tmp_path / "miniconda" / "envs" / "science")
    (home / ".conda").mkdir()
    (home / ".conda" / "environments.txt").write_text(f"{conda}\n/gone\n\n")
    assert candidates(root, root) == [own, other, shared, conda]
    assert version_of(python_in(conda)) == "3.12.4" and version_of(python_in(own)) == "3.13.1"


def test_the_picked_one_is_used_until_it_is_gone(tmp_path, home):
    root, elsewhere = tmp_path / "p", _conda(tmp_path / "elsewhere")
    own = _venv(root / ".venv")
    choose(root, elsewhere)
    assert chosen(root) == elsewhere and environment_python(root) == elsewhere / "bin/python"
    assert elsewhere in candidates(root, root) and chosen(tmp_path / "another") is None
    worktree = root / ".candide" / "worktrees" / "w"
    worktree.mkdir(parents=True)
    assert environment_python(worktree) == elsewhere / "bin/python"
    (elsewhere / "bin/python").unlink()
    assert environment_python(root) == own / "bin/python"
    (elsewhere / "bin/python").touch()
    choose(root, None)
    assert environment_python(root) == own / "bin/python"


def test_what_is_no_environment_is_refused(tmp_path, home):
    (tmp_path / "x" / "bin").mkdir(parents=True)
    (tmp_path / "x" / "bin" / "python").touch()
    with pytest.raises(ValueError, match="not a Python environment"):
        choose(tmp_path, tmp_path / "x")
    assert chosen(tmp_path) is None


@pytest.mark.parametrize("python", ["e/bin/python", "e/Scripts/python.exe", "e/python.exe"])
def test_the_folder_of_a_python(python):
    assert folder_of(pathlib.Path(python)) == pathlib.Path("e")
