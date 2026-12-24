import json
import subprocess
import sys

import pytest

from candide.core import tools


def _result(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class _Pip:
    """Stands in for subprocess.run: records the calls, makes the venv's python when a venv is
    built, and answers `pip list` from `listings`, one per call."""

    def __init__(self, failing=False, listings=()):
        self.calls = []
        self._failing = failing
        self._listings = list(listings)

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv[1:4] == ["-I", "-m", "venv"] or argv[1:2] == ["venv"]:
            tools.executable("python").parent.mkdir(parents=True, exist_ok=True)
            tools.executable("python").touch()
            return _result()
        if "list" in argv:
            return _result(stdout=json.dumps(self._listings.pop(0)))
        if self._failing:
            return _result(1, stderr="Collecting ty\nERROR: No matching distribution found for ty\n")
        return _result()


def test_install_builds_the_venv_once_and_pip_installs_the_requirement():
    pip = _Pip()

    tools.install("ty", run=pip)
    tools.install("ty", run=pip)

    python = str(tools.executable("python"))
    assert pip.calls == [
        [sys.executable, "-I", "-m", "venv", "--clear", str(tools.tools_dir())],
        [python, "-I", "-m", "pip", "install", "ty"],
        [python, "-I", "-m", "pip", "install", "ty"],
    ]


def test_a_half_made_venv_is_rebuilt_on_the_next_install():
    # an interrupted creation leaves the python behind, but never the ready marker
    tools.executable("python").parent.mkdir(parents=True)
    tools.executable("python").touch()
    pip = _Pip()

    tools.install("ty", run=pip)

    assert pip.calls[0] == [sys.executable, "-I", "-m", "venv", "--clear", str(tools.tools_dir())]
    assert pip.calls[1][1:5] == ["-I", "-m", "pip", "install"]


def test_a_bundled_app_builds_the_venv_with_its_uv_on_a_python_that_stays_put(monkeypatch):
    # an AppImage's own python moves on every launch (a new mount): a venv made from it breaks
    monkeypatch.setenv("CANDIDE_UV", "/app/uv")
    pip = _Pip()

    tools.install("ty", run=pip)

    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    assert pip.calls[0] == [
        "/app/uv", "venv", "--clear", "--seed", "--python", version,
        "--python-preference", "only-managed", str(tools.tools_dir()),
    ]
    assert pip.calls[1][1:5] == ["-I", "-m", "pip", "install"]


def test_a_failed_pip_run_raises_with_its_last_line():
    with pytest.raises(tools.InstallError) as error:
        tools.install("ty", run=_Pip(failing=True))

    assert str(error.value) == "ERROR: No matching distribution found for ty"


def test_upgrade_names_the_requirements_whose_version_changed():
    pip = _Pip(
        listings=[
            [{"name": "basedpyright", "version": "1.0"}, {"name": "ty", "version": "0.1"}],
            [{"name": "basedpyright", "version": "1.1"}, {"name": "ty", "version": "0.1"}],
        ]
    )

    assert tools.upgrade(["basedpyright", "ty"], run=pip) == ["basedpyright"]
