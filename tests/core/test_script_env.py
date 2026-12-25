import os
import subprocess

import pytest

from candide.core import script_env
from candide.core.python_env import uv_program
from candide.core.python_packages import packages_of

SCRIPT = "# /// script\n# dependencies = []\n# ///\nprint(1)\n"


def _uv(tmp_path, monkeypatch, body):
    fake = tmp_path / "uv"
    fake.write_text(f"#!/bin/sh\necho \"$@\" >> '{tmp_path}/asked'\n{body}\n")
    fake.chmod(0o755)
    monkeypatch.setattr(script_env, "uv_program", lambda: str(fake))


@pytest.mark.skipif(os.name == "nt", reason="the stand-in for uv is a shell script")
def test_only_an_environment_of_scripts_counts_and_nothing_is_downloaded(tmp_path, monkeypatch):
    for folder in (tmp_path / ".venv", tmp_path / "environments-v2" / "a-1f"):
        (folder / "bin").mkdir(parents=True)
        (folder / "pyvenv.cfg").touch()
        _uv(tmp_path, monkeypatch, f"echo '{folder}/bin/python'")
        found = script_env.script_python(tmp_path / "a.py", tmp_path)
        assert found == (folder / "bin" / "python" if folder.name == "a-1f" else None)
    assert "--offline --no-python-downloads --script" in (tmp_path / "asked").read_text()
    _uv(tmp_path, monkeypatch, "exit 2")
    assert script_env.script_python(tmp_path / "a.py", tmp_path) is None
    monkeypatch.setattr(script_env, "uv_program", lambda: None)
    assert script_env.script_python(tmp_path / "a.py", tmp_path) is None


@pytest.mark.skipif(uv_program() is None, reason="no uv")
def test_the_real_uv_names_it_once_the_script_ran(tmp_path, monkeypatch):
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "cache"))
    script = tmp_path / "a.py"
    script.write_text(SCRIPT)
    assert script_env.script_python(script, tmp_path) is None
    ran = subprocess.run([uv_program(), "run", "--offline", "--script", "a.py"], cwd=tmp_path, capture_output=True, text=True)
    if ran.returncode:
        pytest.skip(ran.stderr)  # it has no Python of its own here
    python = script_env.script_python(script, tmp_path)
    assert python is not None and packages_of(python.parent.parent)
