import time

import pytest

from candide.core.packages_named import packages_for
from candide.core.python_env import read_project
from candide.core.python_packages import PROJECT, asked_by
from candide.core.python_setup import needs_in_setup

SETUP = """
from setuptools import setup, find_packages
readme = open("README.rst").read()
base = ["PySide2", 'broni>=1; python_version > "3"']
requirements = base + ["matplotlib"]
extras = {"docs": ["sphinx"], "computed": read(), 3: ["x"]}
setup(name="demo", install_requires=requirements, extras_require=extras, packages=find_packages())
"""


def test_what_a_setup_py_asks_for(tmp_path):
    (tmp_path / "setup.py").write_text(SETUP)
    assert needs_in_setup(tmp_path) == [("", ["PySide2", 'broni>=1; python_version > "3"', "matplotlib"]), ("docs", ["sphinx"])]
    project = read_project(tmp_path)
    assert asked_by(tmp_path, project) == {"pyside2": (PROJECT,), "broni": (PROJECT,), "matplotlib": (PROJECT,), "sphinx": ("docs",)}
    assert packages_for(tmp_path, tmp_path, project, ("PySide2", "nowhere")) == {"PySide2": "PySide2"}


def test_what_a_setup_cfg_asks_for(tmp_path):
    (tmp_path / "setup.py").write_text("import setuptools\nsetuptools.setup()\n")
    (tmp_path / "setup.cfg").write_text("[options]\ninstall_requires =\n    numpy>=1.2\n    # not this\n    scipy\n[options.extras_require]\ntest = pytest\n")
    assert needs_in_setup(tmp_path) == [("", ["numpy>=1.2", "scipy"]), ("test", ["pytest"])]


def test_a_pyproject_that_names_its_needs_is_the_one_read(tmp_path):
    (tmp_path / "setup.py").write_text(SETUP)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\ndependencies = ["numpy"]\n')
    assert asked_by(tmp_path, read_project(tmp_path)) == {"numpy": (PROJECT,)}


@pytest.mark.parametrize("text", ["a = a\nsetup(install_requires=a)", "a = a + a\nsetup(install_requires=a)", "setup(install_requires=" + "[" * 5000, "setup(", "setup(**x)", "\0"],
                         ids=["itself", "twice", "deep", "broken", "computed", "zero"])
def test_a_setup_py_nothing_is_known_of(tmp_path, text):
    (tmp_path / "setup.py").write_text(text)
    began = time.process_time()
    assert needs_in_setup(tmp_path) == []
    assert time.process_time() - began < 1
