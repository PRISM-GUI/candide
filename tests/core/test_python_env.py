import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest

from candide.core import python_env, refused
from candide.core.python_env import PythonProject, creation, installing_itself, is_making, python_named, read_project, sees_the_system, version_of
from candide.core.python_packages import adding, updating

PACKAGE = """
[project]
name = "demo"
[project.optional-dependencies]
dev = []
docs = []
"--index-url" = []
[dependency-groups]
test = []
[build-system]
requires = []
build-backend = "hatchling.build"
"""


def _project(root, text):
    (root / "pyproject.toml").write_text(text)
    return read_project(root)


def test_a_project_is_one_that_says_what_it_needs(tmp_path):
    assert read_project(tmp_path) is None
    assert _project(tmp_path, "[tool.ruff]\nline-length = 100\n") is None  # a C++ project with a tool or two
    assert _project(tmp_path, "[project\n") is None
    (tmp_path / "requirements-test.txt").touch()
    (tmp_path / "requirements.txt").touch()
    (tmp_path / "requirements-gpu.txt").touch()
    found = read_project(tmp_path)
    assert found.suggested == ("requirements-test.txt", "requirements.txt") and not found.package


def test_the_python_a_web_host_is_told_is_proposed(tmp_path):
    assert python_named(tmp_path) == ""
    for said, version in {"python-3.12.1\n": "3.12", "python-3.9": "3.9", "python-2.7.18": "", "python-3.6.8": "", "-p evil": "", "nodejs-20": ""}.items():
        (tmp_path / "runtime.txt").write_text(said)
        assert python_named(tmp_path) == version
    (tmp_path / "runtime.txt").write_text("python-3.12.1")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'a'\nrequires-python = '>=3.13'\n")
    assert python_named(tmp_path) == ""


@pytest.mark.parametrize(("line", "version"), [
    ("  - python=3.10  # your beloved programming language! :)", "3.10"), ("- 'python==3.11.*'", "3.11"), ("  - python=3.6", ""),
    ("  - python>=3.9", ""), ("  - python-graphviz=3.10", ""), ("  - ipython=8.17", ""),
])
def test_the_python_of_condas_file_is_proposed(tmp_path, line, version):
    (tmp_path / "environment.yml").write_text(f"name: a\ndependencies:\n  - scipy=1.11\n{line}\n  - pip\n")
    assert python_named(tmp_path) == version


def test_the_files_of_a_requirements_folder_can_be_chosen(tmp_path):
    """As in many a Django project."""
    (tmp_path / "requirements.txt").write_text("-r requirements/production.txt\n")
    assert read_project(tmp_path).choices == ("requirements.txt",)
    (tmp_path / "requirements").mkdir()
    for name in ("base.txt", "local.txt", "production.txt", "-x.txt", "notes.md"):
        (tmp_path / "requirements" / name).touch()
    found = read_project(tmp_path)
    assert found.choices == ("requirements.txt", "requirements/base.txt", "requirements/local.txt", "requirements/production.txt")
    assert found.suggested == ("requirements.txt", "requirements/local.txt")
    assert creation(tmp_path, found, uv="uv", with_=("requirements/local.txt",))[-1][-2:] == ["-r", "requirements/local.txt"]


def test_what_the_tests_need_may_be_beside_them(tmp_path):
    """As in ansible-runner; alone, as in many a project in C, it makes no project in Python."""
    (tmp_path / "test").mkdir()
    for name in ("requirements.txt", "requirements-dev.txt", "requirements-docs.txt", "data.txt"):
        (tmp_path / "test" / name).touch()
    assert read_project(tmp_path) is None
    found = _project(tmp_path, '[project]\nname = "a"\nversion = "1"\n')
    assert found.choices == ("test/requirements-dev.txt", "test/requirements-docs.txt", "test/requirements.txt")
    assert found.suggested == ("test/requirements-dev.txt", "test/requirements.txt")


def test_extras_and_groups_are_read_and_no_name_can_be_an_option(tmp_path):
    found = _project(tmp_path, PACKAGE)
    assert found.choices == ("dev", "docs", "test") and found.suggested == ("dev", "test")
    assert found.package and not found.by_uv and not found.compiles
    assert _project(tmp_path, PACKAGE.replace("hatchling.build", "mesonpy")).compiles


def test_the_extras_of_a_setup_py_or_a_setup_cfg_can_be_chosen(tmp_path):
    (tmp_path / "setup.py").write_text("tests = ['pytest', 'ddt']\nextras = {'testing': tests, '--no-deps': [], 'all': sum([], [])}\nsetup(extras_require=extras)\n")
    found = read_project(tmp_path)
    assert found.choices == ("testing", "all") and found.with_pytest == ("testing",) and "testing" in found.suggested
    assert any(".[testing]" in argv for argv in creation(tmp_path, found, uv="uv", with_=("testing",)))
    (tmp_path / "setup.py").write_text("setup()\n")
    assert read_project(tmp_path).choices == ()  # read again once it changed
    (tmp_path / "setup.cfg").write_text("[options.extras_require]\ndocs = sphinx\n")
    assert read_project(tmp_path).choices == ("docs",)


def test_the_group_that_has_pytest_is_suggested_whatever_its_name(tmp_path):
    groups = '[project]\nname = "demo"\nversion = "1"\n[dependency-groups]\ndocs = ["pytest-sphinx"]\nci = ["ruff", "PyTest>=8.2"]\nmaintain = [{include-group = "ci"}, "twine"]\n'
    assert _project(tmp_path, groups).suggested == ("ci",)
    assert _project(tmp_path, groups + 'test = ["pytest"]\n').suggested == ("test",)
    assert _project(tmp_path, groups + 'dev = ["ruff"]\n').suggested == ("ci", "dev")
    assert _project(tmp_path, groups + 'dev = [{include-group = "ci"}]\n').suggested == ("dev",)
    assert _project(tmp_path, groups + 'dev = [{include-group = "dev"}, 3]\n').suggested == ("ci", "dev")


@pytest.mark.timeout(10)
def test_groups_that_include_each_other_are_each_read_once(tmp_path):
    every = ", ".join(f'{{include-group = "g{number}"}}' for number in range(60))
    groups = "".join(f"g{number} = [{every}]\n" for number in range(60))
    assert _project(tmp_path, f"[project]\nname = \"demo\"\n[dependency-groups]\n{groups}").suggested == ()


def test_the_commands_for_a_package(tmp_path):
    found = _project(tmp_path, PACKAGE)
    assert creation(tmp_path, found, uv="uv", version="3.13", with_=("dev", "test")) == [
        ["uv", "venv", "--python", "3.13", ".venv"],
        ["uv", "pip", "install", "--python", ".venv", "-e", ".[dev]", "--group", "test"],
    ]
    assert creation(tmp_path, found, uv="uv", with_=("dev",), itself=False)[1][5:] == ["-r", "pyproject.toml", "--extra", "dev"]
    made, installed = creation(tmp_path, found, uv=None, with_=("dev",))
    assert made[1:] == ["-I", "-m", "venv", ".venv"]
    assert pathlib.Path(installed[0]).parts[0] == ".venv" and installed[1:] == ["-I", "-m", "pip", "install", "-e", ".[dev]"]


MESON = PACKAGE.replace("requires = []", 'requires = ["meson-python>=0.14", "numpy", "--index-url=x"]').replace("hatchling.build", "mesonpy")


def test_a_package_that_builds_itself_again_when_imported_keeps_its_builders(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.python_env.shutil.which", lambda name: None)
    found = _project(tmp_path, MESON)
    builders = ["meson-python>=0.14", "numpy", "ninja"]
    kept = ["--no-build-isolation-package", "demo"]
    into = ["uv", "pip", "install", "--python", ".venv"]
    assert creation(tmp_path, found, uv="uv", with_=("dev",)) == [["uv", "venv", ".venv"], [*into, *builders], [*into, *kept, "-e", ".[dev]"]]
    assert creation(tmp_path, found, uv="uv", itself=False)[1] == [*into, *builders]  # Meson builds it in its folder too
    assert len(creation(tmp_path, found, uv="uv", itself=False)) == 3
    scikit = _project(tmp_path, MESON.replace("mesonpy", "scikit_build_core.build"))
    assert creation(tmp_path, scikit, uv="uv")[1:] == [[*into, *builders[:2]], [*into, "-e", "."]]
    found = _project(tmp_path, MESON)
    _made, first, then = creation(tmp_path, found, uv=None)
    assert first[4:] == ["install", *builders] and then[4:] == ["install", "--no-build-isolation", "-e", "."]
    python = tmp_path / ".venv" / "bin" / "python"
    into[-1] = str(python)
    assert installing_itself(python, found, uv="uv") == [[*into, *builders], [*into, *kept, "-e", "."]]
    assert installing_itself(python, _project(tmp_path, PACKAGE + "\n"), uv="uv") == [[*into, "-e", "."]]
    (tmp_path / "uv.lock").touch()
    assert creation(tmp_path, _project(tmp_path, MESON), uv="uv", with_=("dev",)) == [
        ["uv", "sync", "--extra", "dev", "--no-install-project"],
        ["uv", "pip", "install", "--python", ".venv", *builders],
        ["uv", "sync", "--inexact", "--extra", "dev", *kept],
    ]


def test_a_builder_that_comes_from_elsewhere_is_left_to_uv(tmp_path):
    said = '\n[tool.uv.sources]\nMeson_Python = {git = "https://x.org/a"}\n'
    into = ["uv", "pip", "install", "--python", ".venv"]
    alone = [["uv", "venv", ".venv"], [*into, "-e", "."]]
    assert creation(tmp_path, _project(tmp_path, MESON + said), uv="uv") == alone  # it follows them when it builds the project apart
    below = tmp_path / "python"
    below.mkdir()
    assert creation(below, _project(below, MESON), uv="uv") == alone  # a workspace's hold in the folders below


def test_a_package_meson_builds_takes_no_more_of_the_computer_than_other_builds(tmp_path):
    found, python = _project(tmp_path, MESON), tmp_path / "python"
    limit = ["--config-settings-package", "demo:compile-args=-j4"]
    assert creation(tmp_path, found, uv="uv", most=4)[-1][5:9] == [*limit, *("--no-build-isolation-package", "demo")]
    assert "--config-settings=compile-args=-j4" in creation(tmp_path, found, uv=None, most=4)[-1]
    assert installing_itself(python, found, uv="uv", most=4)[-1][5:7] == limit
    assert not any("compile-args" in str(each) for each in creation(tmp_path, _project(tmp_path, PACKAGE), uv="uv", most=4))
    (tmp_path / "uv.lock").touch()
    assert limit[1] in creation(tmp_path, _project(tmp_path, MESON), uv="uv", most=4)[-1]


def test_without_uv_another_python_of_this_computer_makes_it(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.python_env.programs.find", lambda name: "/bin/python3.12" if name == "python3.12" else None)
    found = _project(tmp_path, PACKAGE)
    assert creation(tmp_path, found, uv=None, version="3.12")[0] == ["/bin/python3.12", "-I", "-m", "venv", ".venv"]
    with pytest.raises(ValueError, match="not on this computer"):
        creation(tmp_path, found, uv=None, version="3.8")


def test_uv_keeps_the_environment_of_a_project_it_locked(tmp_path):
    (tmp_path / "uv.lock").touch()
    found = _project(tmp_path, PACKAGE)
    assert creation(tmp_path, found, uv="uv", with_=("docs", "test"), itself=False) == [
        ["uv", "sync", "--extra", "docs", "--group", "test", "--no-install-project"]
    ]
    assert creation(tmp_path, found, uv="uv", keep=True) == [["uv", "sync", "--inexact"]]


def test_requirements_files(tmp_path):
    (tmp_path / "requirements.txt").touch()
    found = read_project(tmp_path)
    assert creation(tmp_path, found, uv="uv", with_=found.suggested)[1][5:] == ["-r", "requirements.txt"]
    assert creation(tmp_path, found, uv="uv") == [["uv", "venv", ".venv"]]


def test_what_cannot_be_asked(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.python_env.programs.find", lambda name: None)
    found = _project(tmp_path, PACKAGE)
    for asked in ({"with_": ("--index-url",)}, {"with_": ("nope",)}, {"version": "--clear"}, {"version": "3.8", "uv": None}, {"itself": False, "uv": None}):
        with pytest.raises(ValueError):
            creation(tmp_path, found, **{"uv": "uv", **asked})


def test_only_an_environment_is_replaced(tmp_path):
    found = _project(tmp_path, PACKAGE)
    folder = tmp_path / ".venv"
    folder.mkdir()
    (folder / "work").touch()
    with pytest.raises(ValueError, match="no environment"):
        creation(tmp_path, found, uv="uv")
    (folder / "pyvenv.cfg").write_text("home = /usr/bin\nversion = 3.14.7\n")
    assert "--clear" in creation(tmp_path, found, uv="uv")[0]
    assert version_of(folder / "bin" / "python") == "3.14.7"
    folder.rename(tmp_path / "shared")
    folder.symlink_to(tmp_path / "shared")
    with pytest.raises(ValueError):  # it may be somebody else's too
        creation(tmp_path, found, uv="uv")


SYSTEM = "/usr/bin/python3"


def test_an_environment_that_sees_the_packages_of_the_system_is_made_with_it(tmp_path):
    found = _project(tmp_path, PACKAGE)
    made, installed = creation(tmp_path, found, uv="uv", system=SYSTEM)
    assert made == ["uv", "venv", "--system-site-packages", "--python", SYSTEM, ".venv"] and is_making(made)
    assert installed[5:] == ["-e", "."]
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("version = 3.14.0\n")
    assert creation(tmp_path, found, uv="uv", system=SYSTEM)[0] == ["uv", "venv", "--clear", "--system-site-packages", "--python", SYSTEM, ".venv"]


def test_with_pip_the_python_of_the_system_makes_it(tmp_path):
    made, installed = creation(tmp_path, _project(tmp_path, PACKAGE), uv=None, system=SYSTEM)
    assert made == [SYSTEM, "-I", "-m", "venv", "--system-site-packages", ".venv"] and is_making(made)
    assert pathlib.Path(installed[0]).parts[0] == ".venv"


def test_a_project_of_uv_is_told_the_python_of_the_system_each_time(tmp_path):
    (tmp_path / "uv.lock").touch()
    made, synced = creation(tmp_path, _project(tmp_path, PACKAGE), uv="uv", system=SYSTEM, with_=("dev",))
    assert made == ["uv", "venv", "--system-site-packages", "--python", SYSTEM, ".venv"] and is_making(made)
    assert synced == ["uv", "sync", "--python", SYSTEM, "--extra", "dev"] and not is_making(synced)
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("version = 3.14.0\n")
    assert creation(tmp_path, _project(tmp_path, PACKAGE), uv="uv", system=SYSTEM)[0][2] == "--clear"


def test_an_environment_that_is_kept_keeps_seeing_the_system(tmp_path):
    found = _project(tmp_path, PACKAGE)
    assert creation(tmp_path, found, uv="uv", system=SYSTEM, keep=True) == [["uv", "pip", "install", "--python", ".venv", "-e", "."]]
    (tmp_path / "uv.lock").touch()
    assert creation(tmp_path, _project(tmp_path, PACKAGE), uv="uv", system=SYSTEM, keep=True) == [["uv", "sync", "--inexact", "--python", SYSTEM]]


def test_a_version_and_the_python_of_the_system_cannot_be_asked_together(tmp_path):
    found = _project(tmp_path, PACKAGE)
    for uv in ("uv", None):
        with pytest.raises(ValueError):
            creation(tmp_path, found, uv=uv, version="3.13", system=SYSTEM)


@pytest.mark.parametrize(("said", "there"), [
    ("include-system-site-packages = true\n", True),
    ("include-system-site-packages = false\n", False),
    ("Include-System-Site-Packages=TRUE\n", True),
    ("include-system-site-packages   =   true\n", True),
    ("version = 3.14.0\n", False),
    ("", False),
])
def test_an_environment_says_whether_it_sees_the_packages_of_the_system(tmp_path, said, there):
    (tmp_path / "pyvenv.cfg").write_text(said)
    assert sees_the_system(tmp_path) is there
    assert sees_the_system(tmp_path / "nowhere") is False


def test_a_refused_offer_stays_refused_in_its_project(tmp_path):
    other = tmp_path / "other"
    refused.refuse(tmp_path, "a")
    refused.refuse(tmp_path, "b")
    assert refused.is_refused(tmp_path, "a") and refused.is_refused(tmp_path, "b")
    assert not refused.is_refused(other, "a") and not refused.is_refused(tmp_path, "c")


@pytest.mark.parametrize(("said", "there"), [
    ("numpy\n", False), ("numpy  # -e .\n", False), ("-r requirements/base.txt\n", False), ("./vendored\n", False), ("pytest-cov\n", False),
    ("-e .[brotli,cli]\n", True), ("--editable=.\n", True), (". # itself\n", True), ("numpy\npytest==8.4.1\n", True),
])
def test_the_requirements_file_one_works_with_is_a_choice_beside_a_project_table(tmp_path, said, there):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "a"\n[project.optional-dependencies]\nbrotli = ["brotli"]\n')
    (tmp_path / "requirements.txt").write_text(said)
    assert read_project(tmp_path).suggested == (("requirements.txt",) if there else ())
    (tmp_path / "requirements.txt").write_text("numpy\n\n\n")
    assert read_project(tmp_path).choices == ("brotli",)


def test_a_project_is_read_again_only_when_it_changes(tmp_path, monkeypatch):
    from candide.core import python_env

    reads, read = [], python_env.pyproject_of
    monkeypatch.setattr(python_env, "pyproject_of", lambda root: reads.append(root) or read(root))
    assert read_project(tmp_path) is None and read_project(tmp_path) is None and len(reads) == 1
    (tmp_path / "requirements.txt").write_text("numpy\n")
    assert read_project(tmp_path).files == ("requirements.txt",)
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "a"\n')
    assert read_project(tmp_path).declared and not read_project(tmp_path).extras
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "a"\n[project.optional-dependencies]\ntest = []\n')
    assert read_project(tmp_path).extras == ("test",)
    assert len(reads) == 4


def test_the_requirements_files_beside_a_project_table_are_choices(tmp_path):
    for name in ("requirements.txt", "requirements_dev.txt", "requirements-docs.txt"):
        (tmp_path / name).write_text("ddt\n")
    said = '[project]\nname = "a"\n[build-system]\nbuild-backend = "flit_core.buildapi"\n'
    (tmp_path / "pyproject.toml").write_text(said)
    project = read_project(tmp_path)
    assert project.choices == ("requirements-docs.txt", "requirements_dev.txt") and project.suggested == ("requirements_dev.txt",)
    assert creation(tmp_path, project, uv="uv", with_=project.suggested)[1][5:] == ["-e", ".", "-r", "requirements_dev.txt"]
    (tmp_path / "pyproject.toml").write_text(f'{said}[dependency-groups]\ndev = ["ddt"]\n')
    assert read_project(tmp_path).suggested == ("dev",)
    (tmp_path / "uv.lock").touch()
    assert read_project(tmp_path).choices == ("dev",)


def test_a_file_named_test_requirements_is_one_too(tmp_path):
    for name in ("requirements.txt", "test-requirements.txt", "docs_requirements.txt", "myrequirements.txt", "requirements-requirements.txt"):
        (tmp_path / name).write_text("pytest\n")
    project = read_project(tmp_path)
    assert project.files == ("docs_requirements.txt", "requirements-requirements.txt", "requirements.txt", "test-requirements.txt")
    assert project.suggested == ("requirements.txt", "test-requirements.txt")


POETRY = """
[tool.poetry]
name = "demo"
version = "1.0"
description = ""

[tool.poetry.dependencies]
python = "^3.9"
requests = "^2.31"
pytest = { version = "^8", optional = true }
pytest-cov = { version = "^5", optional = true }

[tool.poetry.extras]
test = ["pytest", "pytest-cov"]

[tool.poetry.group.docs.dependencies]
sphinx = "^7"

[tool.poetry.group.dev.dependencies]
ruff = "^0.5"

[tool.poetry.dev-dependencies]
black = "^24"

[[tool.poetry.source]]
name = "mine"
url = "https://pypi.mine.example/simple"

[build-system]
requires = ["poetry-core"]
build-backend = "poetry.core.masonry.api"
"""

INDEX = ["--index-url", "https://pypi.mine.example/simple"]


def test_a_project_of_poetry_is_read_from_its_own_table(tmp_path):
    found = _project(tmp_path, POETRY)
    assert found.by_poetry and found.declared and not found.package
    assert found.choices == ("test", "docs", "dev") and found.suggested == ("test", "dev")
    assert found.poetry_groups == ("docs", "dev") and found.with_pytest == ("test",)
    (tmp_path / "demo").mkdir()
    assert read_project(tmp_path).package


def test_the_commands_for_a_project_of_poetry(tmp_path):
    (tmp_path / "demo").mkdir()
    found = _project(tmp_path, POETRY)
    assert found.package
    assert creation(tmp_path, found, uv="uv", with_=("test", "dev")) == [
        ["uv", "venv", ".venv"],
        ["uv", "pip", "install", "--python", ".venv", *INDEX, "-e", ".[test]", "ruff>=0.5,<0.6", "black>=24,<25"],
    ]
    into = ["uv", "pip", "install", "--python", ".venv", *INDEX]
    assert creation(tmp_path, found, uv="uv", itself=False)[1] == [*into, "requests>=2.31,<3.0"]


def test_a_project_of_poetry_that_is_no_package_gets_what_it_asks_for(tmp_path):
    found = _project(tmp_path, POETRY)
    assert not found.package
    assert creation(tmp_path, found, uv="uv", with_=("test",)) == [
        ["uv", "venv", ".venv"],
        ["uv", "pip", "install", "--python", ".venv", *INDEX, "requests>=2.31,<3.0", "pytest>=8,<9", "pytest-cov>=5,<6"],
    ]


def test_a_project_of_poetry_with_pip(tmp_path):
    made, installed = creation(tmp_path, _project(tmp_path, POETRY), uv=None, with_=("dev",))
    assert made[1:] == ["-I", "-m", "venv", ".venv"]
    assert pathlib.Path(installed[0]).parts[0] == ".venv"
    assert installed[4:] == ["install", *INDEX, "requests>=2.31,<3.0", "ruff>=0.5,<0.6", "black>=24,<25"]


def test_a_lock_of_uv_beside_what_only_poetry_says_is_not_followed(tmp_path):
    (tmp_path / "uv.lock").write_text("")
    found = _project(tmp_path, POETRY)
    assert not found.by_uv and "requests>=2.31,<3.0" in creation(tmp_path, found, uv="uv")[1]


def test_a_lock_of_uv_beside_groups_that_only_poetry_has_is_not_followed(tmp_path):
    (tmp_path / "uv.lock").write_text("")
    found = _project(tmp_path, '[project]\nname = "demo"\ndependencies = ["a"]\n[tool.poetry.group.test.dependencies]\npytest = "^9.0"\n')
    assert not found.by_uv and creation(tmp_path, found, uv="uv", with_=("test",))[-1][-3:] == ["-r", "pyproject.toml", "pytest>=9.0,<10.0"]


def test_a_project_that_poetry_says_is_no_package_is_not_installed(tmp_path):
    said = '[project]\nname = "demo"\ndependencies = ["a"]\n[tool.poetry]\npackage-mode = false\n[build-system]\nrequires = ["poetry-core"]\nbuild-backend = "poetry.core.masonry.api"\n'
    found = _project(tmp_path, said)
    assert not found.package and "-e" not in creation(tmp_path, found, uv="uv")[1]


def test_what_is_added_later_comes_from_the_indexes_of_poetry(tmp_path):
    (tmp_path / "demo").mkdir()
    found = _project(tmp_path, POETRY)
    python = tmp_path / ".venv" / "bin" / "python"
    assert installing_itself(python, found, uv="uv") == [["uv", "pip", "install", "--python", str(python), *INDEX, "-e", "."]]
    assert adding(found, python, "a", "", uv="uv") == [["uv", "pip", "install", "--python", str(python), *INDEX, "a"]]
    assert updating(found, python, "a", [], uv=None)[0][-4:] == [*INDEX, "a", "--upgrade"]


ONLY_THERE = POETRY.replace('requests = "^2.31"', 'requests = "^2.31"\ninternal = { version = "^1", source = "corp" }') + """
[[tool.poetry.source]]
name = "corp"
url = "https://corp.example/simple"
priority = "explicit"
"""


def test_a_package_that_names_its_index_is_taken_from_it_alone(tmp_path):
    (tmp_path / "demo").mkdir()
    found = _project(tmp_path, ONLY_THERE)
    there = ["--index-url", "https://corp.example/simple", "--no-deps", "internal>=1,<2"]
    assert creation(tmp_path, found, uv="uv")[1] == ["uv", "pip", "install", "--python", ".venv", *there]
    assert creation(tmp_path, found, uv=None)[1][-4:] == there
    python = tmp_path / ".venv" / "bin" / "python"
    for commands in (installing_itself(python, found, uv="uv"), adding(found, python, "Internal>=1.1", "", uv="uv"), updating(found, python, "internal", [], uv="uv")):
        assert commands[0][:9] == ["uv", "pip", "install", "--python", str(python), *there] and len(commands) == 2
    assert len(adding(found, python, "other", "", uv="uv")) == 1


def test_nothing_is_installed_when_an_index_cannot_be_asked(tmp_path):
    found = _project(tmp_path, ONLY_THERE.replace("https://corp", "http://corp"))
    python = tmp_path / ".venv" / "bin" / "python"
    for ask in (lambda: creation(tmp_path, found, uv="uv"), lambda: installing_itself(python, found, uv="uv"), lambda: adding(found, python, "a", "", uv="uv"), lambda: updating(found, python, "a", [], uv="uv")):
        with pytest.raises(ValueError, match="its index 'corp' has an address"):
            ask()


def test_a_part_with_an_index_of_its_own_is_not_mixed_with_the_others(tmp_path):
    for name, said in (("a", ONLY_THERE), ("b", '[project]\nname = "b"\n')):
        (tmp_path / name).mkdir()
        (tmp_path / name / "pyproject.toml").write_text(said)
    with pytest.raises(ValueError, match="a takes packages from an index of its own"):
        creation(tmp_path, PythonProject(parts=("a", "b")), uv="uv", with_=("a", "b"))


def test_pip_does_not_mix_the_indexes_of_poetry(tmp_path):
    found = _project(tmp_path, POETRY + '[[tool.poetry.source]]\nname = "more"\nurl = "https://more.example/simple"\npriority = "supplemental"\n')
    with pytest.raises(ValueError, match="pip would mix them"):
        creation(tmp_path, found, uv=None)
    assert "--extra-index-url" in creation(tmp_path, found, uv="uv")[1]


def test_the_python_a_project_of_poetry_takes_is_proposed(tmp_path):
    said = '[tool.poetry]\nname = "a"\n[tool.poetry.dependencies]\npython = "{}"\n'
    for version, named in {">=3.9,<3.12": "3.11", "^3.12": "3.14", "^3.9": "", "*": "", ">=3.6,<3.7": "", "~3.12": "3.12"}.items():
        (tmp_path / "pyproject.toml").write_text(said.format(version))
        assert python_named(tmp_path) == named
    (tmp_path / ".python-version").write_text("3.11\n")  # uv reads it itself
    assert python_named(tmp_path) == ""



def test_the_launcher_of_windows_is_asked_for_its_list_only(monkeypatch):
    """To start a Python that is not there, a newer launcher would install it."""
    listed = " -V:3.12 *        C:\\Python312\\python.exe\n -V:3.12-32        C:\\Python312-32\\python.exe\n -3.9-64        C:\\My Programs\\python.exe\n -V:Astral/CPython3.11.9 C:\\uv\\python.exe\n"
    asked = []
    monkeypatch.setattr(python_env, "os", SimpleNamespace(name="nt"))
    run = lambda argv, **_how: asked.append(argv) or SimpleNamespace(stdout=listed)  # noqa: E731
    monkeypatch.setattr(python_env, "subprocess", SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError))
    monkeypatch.setattr(python_env.programs, "find", lambda name, **_how: "py" if name == "py" else None)
    assert python_env._python_named("3.12") == "C:\\Python312\\python.exe" and python_env._python_named("3.9") == "C:\\My Programs\\python.exe"
    with pytest.raises(ValueError, match="3.8 is not on this computer"):
        python_env._python_named("3.8")
    assert asked == [["py", "-0p"]] * 3


def test_the_python_that_runs_candide_needs_no_name_on_the_path(monkeypatch):
    monkeypatch.setattr(python_env.programs, "find", lambda _name, **_how: None)
    assert python_env._python_named("{0.major}.{0.minor}".format(sys.version_info)) == sys.executable


def test_a_project_that_asks_for_uv_gets_its_lock(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "it"\nversion = "1"\n\n[tool.uv]\nmanaged = true\n')
    made = creation(tmp_path, read_project(tmp_path), uv="uv")
    assert made[-1][:2] == ["uv", "sync"]  # which writes uv.lock
