import time

import pytest

from candide.core.packages_named import builders_with, modules_not_found, not_run_by_python, of_pypi, packages_for, with_its_extra
from candide.core.python_env import PythonProject, read_project

PROJECT = """
[project]
name = "demo"
dependencies = ["numpy"]
[project.optional-dependencies]
cli = ["cyclopts>=4", "rich>=13"]
[dependency-groups]
test = ["PyYAML; python_version > '3.9'", {include-group = "x"}]
"""
WORKFLOW = """
jobs:
  build:
    steps:
      - run: python3 -m pip install meson "ddt" cdflib==1.3.16 -r other.txt cyclopts xarray>=2 && echo done
      - run: |
          pip install --upgrade pip \\
            Scikit_Learn[all]  # for the plots
          uv pip install requests ; sh evil
      - run: pip install 'unclosed
"""


def _project(root, workflow=WORKFLOW):
    (root / "pyproject.toml").write_text(PROJECT)
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(workflow)
    return read_project(root)


def test_pydub_gets_what_python_no_longer_has(tmp_path):
    (tmp_path / "requirements.txt").write_text("pydub\n")
    assert packages_for(tmp_path, tmp_path, read_project(tmp_path), ["pyaudioop"]) == {"pyaudioop": "audioop-lts"}


def test_the_modules_that_tests_did_not_find():
    said = ["ModuleNotFoundError: No module named 'ddt'\n", "No module named 'a.b'", "No module named 'demo._core'; No module named 'ddt'", ""]
    assert modules_not_found(said, {"demo._core"}) == ("ddt", "demo._core")
    assert modules_not_found(["meson.build:4:16: ERROR: python3 is missing modules: PySide2, numpy"]) == ("PySide2", "numpy")
    assert modules_not_found(["ImportError: Failed to import system RPM module. Make sure RPM Python bindings are installed on your system."]) == ("rpm",)
    assert modules_not_found(["fixture 'mocker' not found", "fixture 'my_own' not found"]) == ("pytest_mock",)


def test_a_module_is_installed_as_the_project_names_its_package(tmp_path):
    found = packages_for(tmp_path, tmp_path, _project(tmp_path), ("cyclopts", "ddt", "cdflib", "xarray", "sklearn", "yaml", "requests", "evil", "sh", "other", "nowhere"))
    assert found == {
        "cyclopts": "cyclopts>=4", "ddt": "ddt", "cdflib": "cdflib==1.3.16", "xarray": "xarray>=2", "sklearn": "Scikit_Learn[all]", "yaml": "PyYAML",
        "requests": "requests",
    }


def test_the_rest_of_the_extra_comes_with_a_package_of_it(tmp_path):
    project = _project(tmp_path)
    assert with_its_extra(tmp_path, tmp_path, project, ["cyclopts>=4"]) == ("cli", ("cyclopts>=4", "rich>=13"))
    assert with_its_extra(tmp_path, tmp_path, project, ["cyclopts>=4", "ddt"]) == ("", ("cyclopts>=4", "ddt"))
    assert with_its_extra(tmp_path, tmp_path, project, ["PyYAML"]) == ("test", ("PyYAML",))
    (tmp_path / "pyproject.toml").write_text(PROJECT.replace('"rich>=13"', '"rich>=13", "pywin32; sys_platform == \'win32\'", "own @ https://x.org/own.whl"'))
    assert with_its_extra(tmp_path, tmp_path, read_project(tmp_path), ["cyclopts>=4"]) == ("cli", ("cyclopts>=4", "rich>=13"))
    many = ", ".join(f'"p{number}"' for number in range(40))
    (tmp_path / "pyproject.toml").write_text(PROJECT.replace('"rich>=13"', many))
    assert with_its_extra(tmp_path, tmp_path, read_project(tmp_path), ["cyclopts>=4"]) == ("", ("cyclopts>=4",))


@pytest.mark.parametrize("beside, wanted", [
    ("pyyaml jinja2", ("pyyaml", "jinja2")),
    ("--upgrade pyyaml jinja2>=3 && ./go", ("pyyaml", "jinja2>=3")),
    ("pyyaml ./own", ("pyyaml",)),
    ("pyyaml -Ur requirements.txt", ("pyyaml",)),
    ("pyyaml -r requirements.txt jinja2", ("pyyaml",)),
    ("--progress-bar off pyyaml", ("pyyaml",)),
    ("pyyaml requirements.txt", ("pyyaml",)),
    ("pyyaml jinja2;echo hello", ("pyyaml",)),
    ("pyyaml $MORE jinja2", ("pyyaml",)),
    ("pyyaml git+https://x.org/a.git", ("pyyaml",)),
    ("pyyaml " + " ".join(f"p{number}" for number in range(40)), ("pyyaml",)),
])
def test_a_folder_that_names_no_package_gets_what_its_ci_installs_together(tmp_path, beside, wanted):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "a.yml").write_text("      - run: pip install pyyaml\n")
    (tmp_path / ".github" / "workflows" / "b.yml").write_text(f"      - run: pip install {beside}\n")
    assert with_its_extra(tmp_path, tmp_path, PythonProject(), ["pyyaml"]) == ("", wanted)
    (tmp_path / "pyproject.toml").write_text(PROJECT)
    assert with_its_extra(tmp_path, tmp_path, read_project(tmp_path), ["pyyaml"]) == ("", ("pyyaml",))


def test_what_builds_the_project_is_installed_for_a_program_it_brings(tmp_path):
    project = _project(tmp_path)
    lacking = ("shiboken6_generator==6.12.0", "meson-python>=0.16")
    assert builders_with(tmp_path, tmp_path, project, lacking, "shiboken6") == lacking
    assert builders_with(tmp_path, tmp_path, project, lacking, "Shiboken6-generator") == lacking
    assert builders_with(tmp_path, tmp_path, project, lacking, "shib") == builders_with(tmp_path, tmp_path, project, lacking, "qt6") == ()
    assert builders_with(tmp_path, tmp_path, project, ("shiboken6 @ https://x.org/a.whl",), "shiboken6") == ()
    pyproject = tmp_path / "pyproject.toml"
    for said in ('[tool.uv.sources]\nMeson_Python = {git = "https://x.org/a"}\n', '[project.optional-dependencies]\nx = ["shiboken6-generator @ https://x.org/a.whl"]\n'):
        pyproject.write_text(f'[project]\nname = "demo"\n{said}')
        assert builders_with(tmp_path, tmp_path, read_project(tmp_path), lacking, "shiboken6") == ()
    pyproject.write_text(PROJECT)
    (tmp_path / "requirements.txt").write_text("--index-url https://x.org\n")
    assert builders_with(tmp_path, tmp_path, project, lacking, "shiboken6") == ()


def test_what_an_option_takes_is_no_package(tmp_path):
    """black: its group named "release" has a namesake on PyPI, which is anybody's."""
    workflow = "pip install --group ddt\npip install -U --prefer-binary xarray\npip install --no-cache-dir -q cdflib\npip install --log=x cyclopts\n"
    found = packages_for(tmp_path, tmp_path, _project(tmp_path, workflow), ("ddt", "xarray", "cdflib", "cyclopts"))
    assert found == {"cdflib": "cdflib", "cyclopts": "cyclopts>=4"}


def test_nothing_of_a_project_becomes_an_option_or_an_address(tmp_path):
    workflow = "pip install ddt@https://evil.example/x.zip ./xarray cdflib/ xarray.whl --ddt\npip install -e cdflib -r xarray\n"
    assert packages_for(tmp_path, tmp_path, _project(tmp_path, workflow), ("ddt", "xarray", "cdflib")) == {}


@pytest.mark.parametrize("line", [
    "pip install -i https://own.example/ ddt", "pip install --extra-index-url=https://own.example/ ddt", "pip install -fwheels ddt", "uv pip install ddt --index x",
    "pip install ddt '--index-url' x", "PIP_EXTRA_INDEX_URL=x pip install ddt", "env:\n  UV_DEFAULT_INDEX: x\nrun: pip install ddt",
    "pip config set global.index-url x && pip install ddt", "pip install -Uqi https://own.example/ .[test]", "cp pip.conf ~/.config/pip/\npip install .",
])
def test_nothing_is_offered_of_a_project_with_its_own_server(tmp_path, line):
    project = _project(tmp_path, "pip install ddt cdflib\n")
    (tmp_path / ".github" / "workflows" / "a.yml").write_text(f"{line}\n")
    assert packages_for(tmp_path, tmp_path, project, ("ddt", "cdflib", "cyclopts")) == {}


def test_the_projects_own_wheel_is_installed_without_an_index(tmp_path):
    project = _project(tmp_path, "pip install --no-index -U --find-links $W/dist demo && x\npip install ddt demo\n")
    assert packages_for(tmp_path, tmp_path, project, ("ddt", "demo", "dist")) == {"ddt": "ddt"}


@pytest.mark.parametrize("words", [
    "--find-links wheels .", "--find-links wheels -r x.txt", "-f wheels -e .", "-f wheels ./demo", "-f wheels cdflib", "-f wheels demo cdflib", "-f wheels demo[all]",
    "-f https://own.example/ demo", "--find-links=https://own.example/ demo", "-f wheels --requirement=x demo", "-Ur x demo", "-f wheels", "-f",
])
def test_anything_else_installed_without_an_index_is_a_doubt(tmp_path, words):
    project = _project(tmp_path, f"pip install --no-index {words}\npip install ddt\n")
    assert packages_for(tmp_path, tmp_path, project, ("ddt",)) == {}


def test_a_package_from_an_address_is_never_taken_from_pypi(tmp_path):
    project = _project(tmp_path, "pip install 'ddt @ git+https://own.example/ddt'\npip install ddt cdflib\n")
    assert packages_for(tmp_path, tmp_path, project, ("ddt", "cdflib")) == {"cdflib": "cdflib"}


@pytest.mark.parametrize(("more", "found"), [
    ('[tool.uv.sources]\nDDT = {git = "x"}\n', {"cdflib": "cdflib"}), ('[[tool.uv.index]]\nurl = "x"\n', {}), ('[[tool.poetry.source]]\nurl = "x"\n', {}),
    ('[[tool.pdm.source]]\nurl = "x"\n', {}), ('[tool.uv]\npackage = true\n', {"ddt": "ddt", "cdflib": "cdflib"}),
])
def test_what_pyproject_takes_from_elsewhere(tmp_path, more, found):
    _project(tmp_path, "pip install ddt cdflib\n")
    (tmp_path / "pyproject.toml").write_text(PROJECT + more)
    assert packages_for(tmp_path, tmp_path, read_project(tmp_path), ("ddt", "cdflib")) == found


@pytest.mark.parametrize("line", ["--extra-index-url https://own.example/", "-i https://own.example/", "--find-links wheels", "-fwheels"])
def test_a_requirements_file_with_its_own_index(tmp_path, line):
    (tmp_path / "requirements.txt").write_text("cdflib\n")
    assert packages_for(tmp_path, tmp_path, read_project(tmp_path), ("cdflib",)) == {"cdflib": "cdflib"}
    (tmp_path / "requirements").mkdir()
    (tmp_path / "requirements" / "dev.txt").write_text(f"{line}\nddt\n")
    assert packages_for(tmp_path, tmp_path, read_project(tmp_path), ("cdflib",)) == {}


def test_what_python_was_to_run_and_does_not_have():
    assert not_run_by_python("/home/me/a project/.venv/bin/python3: No module named uvicorn") == ("uvicorn",)
    assert not_run_by_python("python: No module named app.__main__; 'app' is a package") == not_run_by_python("done") == ()


def test_a_file_the_requirements_include_may_name_another_index_too(tmp_path):
    (tmp_path / "requirements.txt").write_text("-r deps/all.txt\nddt\n")
    (tmp_path / "deps").mkdir()
    (tmp_path / "deps" / "all.txt").write_text("numpy\n")
    asked = lambda: of_pypi(tmp_path, tmp_path, read_project(tmp_path), ["ddt"])  # noqa: E731
    assert asked() == ("ddt",)
    (tmp_path / "deps" / "all.txt").write_text("--index-url https://own.example/\nnumpy\n")
    assert asked() == ()


@pytest.mark.parametrize("name", ["../elsewhere.txt", "missing.txt", "https://own.example/all.txt", "${WHERE}/all.txt", "deps/first.txt"])
def test_nothing_is_offered_when_an_included_file_is_not_read_or_names_another_index(tmp_path, name):
    """Whatever the project declares beside, and however far the file is."""
    root = tmp_path / "project"
    (root / "deps").mkdir(parents=True)
    _project(root)
    (root / "uv.lock").write_text("version = 1\n")
    (tmp_path / "elsewhere.txt").write_text("numpy\n")
    (root / "deps" / "first.txt").write_text("-r second.in\n")
    (root / "deps" / "second.in").write_text("--extra-index-url https://own.example/\n")
    (root / "requirements.txt").write_text("ddt\n")
    asked = lambda: of_pypi(root, root, read_project(root), ["ddt"])  # noqa: E731
    assert asked() == ("ddt",)
    (root / "requirements.txt").write_text(f"ddt\n-r {name}\n")
    assert asked() == ()


@pytest.mark.parametrize("more", ['[[tool.uv.index]]\nurl = "x"\n', '[tool.uv.sources]\nddt = {index = "x"}\n'])
def test_what_the_folders_above_the_python_project_say_counts(tmp_path, more):
    below = tmp_path / "a" / "b"
    below.mkdir(parents=True)
    project = _project(below)
    (below / "requirements.txt").write_text("ddt\n")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("pip install ddt\n")
    assert packages_for(tmp_path, below, project, ("ddt",)) == {"ddt": "ddt"}
    (tmp_path / "a" / "pyproject.toml").write_text(more)
    assert packages_for(tmp_path, below, project, ("ddt",)) == {}


@pytest.mark.parametrize("text", ["[project\n", "# " + "x" * 1_100_000])
def test_nothing_is_offered_when_a_pyproject_is_not_read(tmp_path, text):
    below = tmp_path / "python"
    below.mkdir()
    project = _project(below)
    (tmp_path / "requirements.txt").write_text("")
    (below / "requirements.txt").write_text("ddt\n")
    assert packages_for(tmp_path, below, project, ("cyclopts",)) == {"cyclopts": "cyclopts>=4"}
    (tmp_path / "pyproject.toml").write_text(text)
    assert packages_for(tmp_path, below, project, ("cyclopts",)) == {}


def test_nothing_is_offered_when_a_file_is_not_read(tmp_path):
    project = _project(tmp_path)
    (tmp_path / "requirements.txt").write_text("ddt\n" * 200_000)
    assert packages_for(tmp_path, tmp_path, project, ("ddt",)) == {}


def test_a_large_workflow_is_read_fast(tmp_path):
    project = _project(tmp_path, "pip install " * 40_000)
    (tmp_path / ".github" / "workflows" / "b.yml").write_text("pip install --no-index a\n" * 18_000)
    started = time.process_time()
    packages_for(tmp_path, tmp_path, project, ("ddt",))
    assert time.process_time() - started < 1


def test_what_everybody_knows_is_offered_to_a_folder_that_names_nothing(tmp_path):
    assert packages_for(tmp_path, tmp_path, PythonProject(), ("numpy", "PIL", "nunpy", "netCDF4", "numexpr", "pywt")) == {
        "numpy": "numpy", "PIL": "pillow", "netCDF4": "netcdf4", "numexpr": "numexpr", "pywt": "pywavelets",
    }  # fmt: skip
    (tmp_path / "numpy").mkdir()
    assert packages_for(tmp_path, tmp_path, PythonProject(), ("numpy",)) == {}
    (tmp_path / "uv.toml").write_text("")
    assert packages_for(tmp_path, tmp_path, PythonProject(), ("PIL",)) == {}


def test_a_collection_needs_ansible_though_it_does_not_say_so(tmp_path):
    (tmp_path / "requirements.txt").write_text("pytest\n")
    assert packages_for(tmp_path, tmp_path, read_project(tmp_path), ["ansible"]) == {}
    (tmp_path / "galaxy.yml").write_text("namespace: community\nname: demo\n")
    assert packages_for(tmp_path, tmp_path, read_project(tmp_path), ["ansible"]) == {"ansible": "ansible-core"}


def test_what_is_no_name_of_a_module_is_none():
    assert modules_not_found(["ModuleNotFoundError: No module named 'test_{{cookiecutter'", "ModuleNotFoundError: No module named 'yaml'"]) == ("yaml",)
