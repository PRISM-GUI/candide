import json
import os
import pathlib

import pytest

from candide.core.kernelspecs import Kernelspec, fitting, folders, installed

R = {"argv": ["R", "--slave", "-e", "IRkernel::main()", "--args", "{connection_file}"], "display_name": "R", "language": "R"}


def _write(place, name, **told):
    folder = place / name
    folder.mkdir(parents=True)
    (folder / "kernel.json").write_text(json.dumps({**R, **told}))
    return folder


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project").mkdir()
    return tmp_path / "project"


@pytest.mark.skipif(os.name == "nt", reason="the folders of Linux and the Macs are no paths on Windows, which takes no /usr as absolute")
def test_jupyters_folders_the_users_first(tmp_path):
    environment = {"HOME": "/home/me", "JUPYTER_PATH": f"/extra{os.pathsep}here", "JUPYTER_DATA_DIR": ""}
    python = pathlib.Path("/env/bin/python")
    assert [str(folder) for folder in folders(python, environment, "linux")] == [
        "/extra/kernels", "/home/me/.local/share/jupyter/kernels", "/env/share/jupyter/kernels",
        "/usr/local/share/jupyter/kernels", "/usr/share/jupyter/kernels",
    ]
    assert "/home/me/Library/Jupyter/kernels" in [str(folder) for folder in folders(python, environment, "darwin")]


def test_a_kernel_is_read_and_the_first_of_a_name_kept(tmp_path, project):
    _write(tmp_path / "mine", "ir", env={"A": "b"}, interrupt_mode="message")
    _write(tmp_path / "machine", "ir", display_name="Another R")
    _write(tmp_path / "machine", "julia-1.11", display_name="Julia 1.11", language="julia")
    julia, r = installed([tmp_path / "mine", tmp_path / "gone", tmp_path / "machine"], project)
    assert (r.name, r.title, r.language, r.in_project) == ("ir", "R", "r", False) and julia.name == "julia-1.11"
    told = json.loads(r.described())
    assert told["argv"] == R["argv"] and told["env"] == {"A": "b"} and told["interrupt_mode"] == "message"


@pytest.mark.parametrize("told", [
    {"argv": []}, {"argv": "R {connection_file}"}, {"argv": ["R"]}, {"argv": ["R", 3, "{connection_file}"]}, {"env": {"A": 1}}, {"env": ["A"]},
])
def test_what_is_no_kernelspec_is_left_out(tmp_path, project, told):
    _write(tmp_path / "mine", "bad", **told)
    (tmp_path / "mine" / "none").mkdir()
    (tmp_path / "mine" / "list").mkdir()
    (tmp_path / "mine" / "list" / "kernel.json").write_text("[1]")
    assert installed([tmp_path / "mine"], project) == []


def test_one_in_the_project_is_known_as_such(tmp_path, project):
    _write(project / ".venv", "here")
    _write(tmp_path / "mine", "runs", argv=[str(project / "kernel"), "{connection_file}"])
    _write(tmp_path / "mine", "near", argv=["./kernel", "{connection_file}"])
    (tmp_path / "mine" / "leads").symlink_to(project / ".venv" / "here")
    _write(tmp_path / "mine", "fine", argv=["/usr/bin/R", "{resource_dir}/x", "{connection_file}"])
    found = installed([project / ".venv", tmp_path / "mine"], project)
    assert {spec.name: spec.in_project for spec in found} == {"here": True, "runs": True, "near": True, "leads": True, "fine": False}


def test_the_projects_python_is_not_there_twice(tmp_path, project):
    _write(tmp_path / "mine", "python3", argv=["python", "-m", "ipykernel_launcher", "-f", "{connection_file}"], language="python")
    _write(tmp_path / "mine", "other", argv=["/opt/py/bin/python", "-m", "ipykernel_launcher", "-f", "{connection_file}"], language="python")
    assert [spec.name for spec in installed([tmp_path / "mine"], project)] == ["other"]


def _spec(name, language, in_project=False):
    return Kernelspec(name, name, language, ("x",), "/", in_project=in_project)


def test_the_kernel_a_notebook_asks_for():
    ir, own, r4, conda = _spec("ir", "r", True), _spec("own", "python", True), _spec("r4", "r"), _spec("conda", "python")
    kernels = [ir, own, r4, conda]
    assert fitting(kernels, "ir", "r") == r4  # the project's own is the user's to choose
    assert fitting(kernels, "Conda", "python") == conda
    assert fitting(kernels, "own", "python") is None and fitting(kernels, "python3", "python") is None
    assert fitting(kernels, "conda", "julia") is None
