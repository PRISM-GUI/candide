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
        self.has_pip = True
        self._failing = failing
        self._listings = list(listings)

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv[1:4] == ["-I", "-m", "venv"] or argv[1:2] == ["venv"]:
            tools.executable("python").parent.mkdir(parents=True, exist_ok=True)
            tools.executable("python").touch()
            return _result()
        if "import pip" in argv:
            return _result(0 if self.has_pip else 1)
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
        [python, "-I", "-c", "import pip"],
        [python, "-I", "-m", "pip", "install", "ty"],
    ]


def test_a_venv_whose_python_became_another_version_is_made_again_with_what_the_user_had():
    """The Python it links to was replaced: it looks in lib/python3.15 and finds nothing, not even pip."""
    pip = _Pip()
    tools.install("ty", run=pip)
    packages = tools.tools_dir() / "lib" / "python3.14" / "site-packages"
    for name in ("ty-0.1", "ruff-1.0", "pip-26.2"):
        (packages / f"{name}.dist-info").mkdir(parents=True)
        (packages / f"{name}.dist-info" / "REQUESTED").touch()
    (packages / "pygls-2.0.dist-info").mkdir()  # came with another
    pip.calls.clear()
    pip.has_pip = False

    tools.install("ty>=0.1", run=pip)

    assert pip.calls[1][1:4] == ["-I", "-m", "venv"]
    assert [call[4:] for call in pip.calls[2:]] == [["install", "ty>=0.1"], ["install", "ruff"]]


def test_a_real_venv_that_lost_its_python_debugs_again(tmp_path):
    venv = [sys.executable, "-I", "-m", "venv", "--without-pip", str(tools.tools_dir())]
    subprocess.run(venv, check=True)
    (tools.tools_dir() / "ready").touch()
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return _result() if "install" in argv else subprocess.run(argv, **kwargs)

    tools.install("debugpy", run=run)

    assert subprocess.run([str(tools.executable("python")), "-I", "-m", "pip", "--version"]).returncode == 0
    assert calls[-1][-2:] == ["install", "debugpy"]


@pytest.mark.skipif(sys.platform == "win32", reason="there it is a copy")
def test_a_real_venv_whose_python_was_removed_is_made_again():
    """Homebrew removes the old Python when it brings the next one: the link leads nowhere."""
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", str(tools.tools_dir())], check=True)
    (tools.tools_dir() / "ready").touch()
    for link in tools.executable("python").parent.glob("python*"):
        link.unlink()
        link.symlink_to("/removed/python")
    asked = tools.tools_dir() / "lib" / "python3.1" / "site-packages" / "ty-0.1.dist-info"
    asked.mkdir(parents=True)
    (asked / "REQUESTED").touch()
    tools.executable("ty").touch()
    assert not tools.has("ty")  # to be offered again
    calls = []

    def run(argv, **kwargs):
        calls.append(argv)
        return _result() if "install" in argv else subprocess.run(argv, **kwargs)

    tools.install("typos", run=run)

    assert tools.executable("python").exists() and not tools.has("ty")
    tools.executable("ty").touch()
    assert tools.has("ty")
    assert [call[-1] for call in calls if "install" in call] == ["typos", "ty"]


def test_with_homebrews_python_the_venv_links_to_the_name_that_stays(monkeypatch, tmp_path):
    version = tmp_path / "Cellar" / "python@3.15" / "3.15.3"
    (version / "bin").mkdir(parents=True)
    (version / "bin" / "python3.15").touch()
    monkeypatch.setattr(sys, "_base_executable", str(version / "bin" / "python3.15"))
    pip = _Pip()
    tools.install("ty", run=pip)
    assert pip.calls[0][0] == sys.executable  # nothing in opt: as before

    lasting = tmp_path / "opt" / "python@3.15" / "bin" / "python3.15"
    lasting.parent.mkdir(parents=True)
    lasting.touch()
    (tools.tools_dir() / "ready").unlink()
    pip.calls.clear()
    tools.install("ty", run=pip)
    assert pip.calls[0][:4] == [str(lasting), "-I", "-m", "venv"]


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
