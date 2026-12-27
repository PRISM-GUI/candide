import time

import pytest

from candide.core.packages_named import of_pypi, packages_for
from candide.core.python_env import read_project
from candide.core.python_packages import PROJECT, asked_by
from candide.core.python_setup import needs_in_setup
from candide.plugins.python_envs import environment_of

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


@pytest.mark.parametrize("text", ["a = a\nsetup(install_requires=a)", "a = a + a\nsetup(install_requires=a)", "setup(install_requires=" + "[" * 5000, "setup(", "setup(**x)", "\0",
                                  "a = [" + "'x'," * 5000 + "]\nsetup(extras_require={" + ",".join(f"'e{n}': a" for n in range(9000)) + "})"],
                         ids=["itself", "twice", "deep", "broken", "computed", "zero", "many times"])
def test_a_setup_py_nothing_is_known_of(tmp_path, text):
    (tmp_path / "setup.py").write_text(text)
    began = time.process_time()
    assert needs_in_setup(tmp_path) == []
    assert time.process_time() - began < 1


@pytest.mark.parametrize("name, text", [
    ("setup.py", SETUP + "\ndependency_links = ['https://own.example/']\n"), ("setup.cfg", "[easy_install]\nindex_url = https://own.example/\n"),
    ("Pipfile", '[[source]]\nurl = "https://own.example/simple"\n'),
    ("Pipfile", 'source = [{name = "x", url = "https://own.example/simple"}]\n'), ("Pipfile", '[[source]]\nurl = '), ("setup.cfg", "x" * 600_000),
], ids=["links", "easy_install", "pipfile", "pipfile in one line", "pipfile broken", "too long"])
def test_nothing_is_offered_from_pypi_to_a_project_with_its_own_server(tmp_path, name, text):
    (tmp_path / "setup.py").write_text(SETUP)
    (tmp_path / "Pipfile").write_text('[[source]]\nurl = "https://pypi.org/simple"\nverify_ssl = true\n')
    project = read_project(tmp_path)
    assert packages_for(tmp_path, tmp_path, project, ("PySide2",)) and of_pypi(tmp_path, tmp_path, project, ["PySide2"]) == ("PySide2",)
    (tmp_path / name).write_text(text)
    assert packages_for(tmp_path, tmp_path, project, ("PySide2", "matplotlib")) == {} and of_pypi(tmp_path, tmp_path, project, ["PySide2"]) == ()


def test_an_environment_made_elsewhere_lacks_nothing_when_another_server_is_asked(tmp_path):
    (tmp_path / "setup.py").write_text(SETUP)
    (tmp_path / "env" / "lib" / "python3.14" / "site-packages").mkdir(parents=True)
    (tmp_path / "env" / "bin").mkdir()
    (tmp_path / "env" / "bin" / "python").touch()
    (tmp_path / "env" / "pyvenv.cfg").write_text("version = 3.14.0\n")
    assert "PySide2" in environment_of(tmp_path).lacking
    (tmp_path / "setup.cfg").write_text("[easy_install]\nfind_links = https://own.example/\n")
    assert environment_of(tmp_path).lacking == ()


def test_a_package_that_uv_takes_from_elsewhere_is_not_lacking(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "d"\nversion = "1"\ndependencies = ["own", "numpy"]\n[tool.uv.sources]\nown = {git = "https://own.example/own"}\n')
    project = read_project(tmp_path)
    assert of_pypi(tmp_path, tmp_path, project, ("own", "numpy", "far @ https://own.example/far.whl")) == ("numpy", "far @ https://own.example/far.whl")
