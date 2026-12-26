import os
import sys

import pytest

from candide.core.python_folder import python_folder
from candide.core.workspace import environment_python

DECLARED = '[project]\nname = "demo"\n'


def _write(root, name, text=DECLARED):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)


def test_the_python_part_of_a_library_in_another_language(tmp_path):
    assert python_folder(tmp_path) == tmp_path
    _write(tmp_path, "crates/core/Cargo.toml")
    _write(tmp_path, "crates/demo-py/pyproject.toml")
    for not_it in ("docs", "tests/data", "third_party/fmt", ".hidden", "a/b/c"):
        _write(tmp_path, f"{not_it}/pyproject.toml")
    _write(tmp_path, "tools/pyproject.toml", "[tool.ruff]\n")
    assert python_folder(tmp_path) == tmp_path / "crates" / "demo-py"
    _write(tmp_path, "requirements.txt", "numpy\n")
    assert python_folder(tmp_path) == tmp_path, "the opened folder is one itself"


def test_two_of_them_are_a_doubt(tmp_path):
    _write(tmp_path, "one/pyproject.toml")
    _write(tmp_path, "two/pyproject.toml")
    assert python_folder(tmp_path) == tmp_path


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs a right there")
def test_a_link_is_not_followed(tmp_path):
    _write(tmp_path, "elsewhere/pyproject.toml")
    (tmp_path / "opened").mkdir()
    os.symlink(tmp_path / "elsewhere", tmp_path / "opened" / "python")
    assert python_folder(tmp_path / "opened") == tmp_path / "opened"


def test_its_environment_is_the_projects(tmp_path):
    _write(tmp_path, "python/pyproject.toml")
    assert environment_python(tmp_path) is None
    _write(tmp_path, "python/.venv/pyvenv.cfg", "")
    _write(tmp_path, "python/.venv/bin/python", "")
    assert environment_python(tmp_path) == tmp_path / "python" / ".venv" / "bin" / "python"
