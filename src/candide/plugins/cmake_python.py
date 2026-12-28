"""What CMake is told of the Python of the project: where the packages of its environment are, as pybind11 and nanobind bring files for CMake,
and what scikit-build-core would say of a package that it builds."""

from __future__ import annotations

import os
import pathlib
import re

from candide.core.python_env import pyproject_of
from candide.core.python_packages import packages_of

_BACKEND = "scikit_build_core"
_NAME = re.compile(r"[A-Za-z0-9][\w.-]{0,200}")
_RELEASE = re.compile(r"\d{1,9}(?:\.\d{1,9}){0,3}")
_OF_THE_PACKAGE = "SKBUILD_PROJECT_"


def with_its_packages(python: pathlib.Path, environment: dict[str, str]) -> dict[str, str]:
    """After the folders that the user or a board's tools name. https://scikit-build-core.readthedocs.io/en/latest/guide/cmakelists.html"""
    said = environment.get("CMAKE_PREFIX_PATH", os.environ.get("CMAKE_PREFIX_PATH", ""))
    places = os.pathsep.join(filter(None, [said, *map(str, packages_of(python.parent.parent))]))
    return {**environment, "CMAKE_PREFIX_PATH": places} if places else environment


def of_scikit_build(root: pathlib.Path, cmake_file: str) -> list[str]:
    """The options that a CMakeLists.txt asks scikit-build-core for: without them project(${SKBUILD_PROJECT_NAME} ...) has no name. One that
    can do without them is built as any other: with SKBUILD, some leave out their own tests."""
    said = pyproject_of(root)
    system, project = said.get("build-system"), said.get("project")
    if _OF_THE_PACKAGE not in cmake_file or not isinstance(system, dict) or not str(system.get("build-backend")).startswith(_BACKEND):
        return []
    given = project if isinstance(project, dict) else {}
    name, version = str(given.get("name", "")), _RELEASE.match(str(given.get("version", "")))
    if not _NAME.fullmatch(name):
        return []
    released = version[0] if version else "0"  # some read it from git
    return [
        "-DSKBUILD=2",
        f"-DSKBUILD_PROJECT_NAME={re.sub('[-.]', '_', name)}",
        f"-DSKBUILD_PROJECT_VERSION={released}",
        f"-DSKBUILD_PROJECT_VERSION_FULL={released}",
    ]
