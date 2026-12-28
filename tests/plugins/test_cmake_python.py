"""A Python package whose C++ is built by CMake, as pybind11's, nanobind's and scikit-build-core's examples."""

import os

import pytest

from candide.plugins.cmake_python import of_scikit_build, with_its_packages

BACKEND = '[build-system]\nrequires = ["scikit-build-core", "pybind11>=3.0"]\nbuild-backend = "scikit_build_core.build"\n'
ASKS = "project(${SKBUILD_PROJECT_NAME} VERSION ${SKBUILD_PROJECT_VERSION} LANGUAGES CXX)\n"


@pytest.mark.parametrize(
    ("project", "cmake_file", "name", "version"),
    [
        ('[project]\nname = "my-pkg.x"\nversion = "1.2.3rc1"\n', ASKS, "my_pkg_x", "1.2.3"),
        ('[project]\nname = "a"\ndynamic = ["version"]\n', ASKS, "a", "0"),
        ('[project]\nname = "a;b"\nversion = "1"\n', ASKS, None, None),
        ("project = 3\n", ASKS, None, None),
        ('[project]\nname = "a"\nversion = "1"\n', "if(NOT SKBUILD)\n  enable_testing()\nendif()\n", None, None),
    ],
)
def test_what_scikit_build_core_would_say(tmp_path, project, cmake_file, name, version):
    (tmp_path / "pyproject.toml").write_text(project + BACKEND)
    given = ["-DSKBUILD=2", f"-DSKBUILD_PROJECT_NAME={name}", f"-DSKBUILD_PROJECT_VERSION={version}", f"-DSKBUILD_PROJECT_VERSION_FULL={version}"]
    assert of_scikit_build(tmp_path, cmake_file) == (given if name else [])


def test_another_backend_says_nothing(tmp_path):
    assert of_scikit_build(tmp_path, ASKS) == []
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "a"\nversion = "1"\n[build-system]\nbuild-backend = "hatchling.build"\n')
    assert of_scikit_build(tmp_path, ASKS) == []


def test_the_packages_come_after_what_the_user_names(tmp_path, monkeypatch):
    python = tmp_path / "bin/python"
    packages = tmp_path / "lib/python3.14/site-packages"
    monkeypatch.delenv("CMAKE_PREFIX_PATH", raising=False)
    assert with_its_packages(python, {"A": "1"}) == {"A": "1"}
    packages.mkdir(parents=True)
    assert with_its_packages(python, {"A": "1"}) == {"A": "1", "CMAKE_PREFIX_PATH": str(packages)}
    monkeypatch.setenv("CMAKE_PREFIX_PATH", "/opt/mine")
    assert with_its_packages(python, {})["CMAKE_PREFIX_PATH"] == f"/opt/mine{os.pathsep}{packages}"
    assert with_its_packages(python, {"CMAKE_PREFIX_PATH": "/opt/board"})["CMAKE_PREFIX_PATH"] == f"/opt/board{os.pathsep}{packages}"
