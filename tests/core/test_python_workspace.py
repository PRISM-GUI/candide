import pathlib

import pytest

from candide.core.python_env import creation, installing_itself, pyproject_of, read_project
from candide.core.python_folder import packages_side_by_side
from candide.core.python_workspace import members

BUILD = '[build-system]\nrequires = []\nbuild-backend = "{}"\n'


def _package(folder: pathlib.Path, backend="hatchling.build") -> None:
    folder.mkdir(parents=True)
    (folder / "pyproject.toml").write_text(f'[project]\nname = "{folder.name}"\nversion = "1"\n' + (BUILD.format(backend) if backend else ""))


@pytest.fixture
def root(tmp_path):
    for name in ("api/one", "plugins/two", "plugins/old", "elsewhere/three"):
        _package(tmp_path / name)
    _package(tmp_path / "plugins/script", backend="")
    (tmp_path / "plugins/notes").mkdir()
    (tmp_path / "pyproject.toml").write_text('[tool.uv.workspace]\nmembers = ["api/*", "plugins/*", "../*", "/etc", "**"]\nexclude = ["plugins/old"]\n[dependency-groups]\ntest = ["pytest"]\n')
    return tmp_path


def _members(root):
    return members(root, pyproject_of(root), pyproject_of)


def test_its_packages_are_those_that_can_be_installed(root, tmp_path_factory):
    try:
        (root / "api" / "link").symlink_to(root / "elsewhere" / "three", target_is_directory=True)
        (root / "api" / "out").symlink_to(tmp_path_factory.mktemp("out"), target_is_directory=True)
    except OSError:
        pass
    _package(root / "api" / "-rf")
    _package(root / "api" / "with space")
    assert _members(root) == ("api/one", "plugins/two")


def test_all_are_installed_as_they_are_in_the_folder(root):
    found = read_project(root)
    assert found.workspace and found.installs and not found.package and not found.compiles and found.suggested == ("test",)
    assert creation(root, found, uv="uv", with_=("test",)) == [
        ["uv", "venv", ".venv"],
        ["uv", "pip", "install", "--python", ".venv", "-e", "api/one", "-e", "plugins/two", "--group", "test"],
    ]
    assert creation(root, found, uv=None)[1][4:] == ["install", "-e", "api/one", "-e", "plugins/two"]
    assert installing_itself(root / ".venv/bin/python", found, uv="uv", members=_members(root))[-1][5:] == ["-e", "api/one", "-e", "plugins/two"]


def test_the_top_folder_may_be_a_package_too(root):
    _top = (root / "pyproject.toml").read_text()
    (root / "pyproject.toml").write_text(_top + '[project]\nname = "all"\nversion = "1"\n' + BUILD.format("hatchling.build"))
    found = read_project(root)
    assert creation(root, found, uv="uv")[1][5:] == ["-e", ".", "-e", "api/one", "-e", "plugins/two"]
    assert creation(root, found, uv="uv", itself=False)[1][5:] == ["-r", "pyproject.toml", "-r", "api/one/pyproject.toml", "-r", "plugins/two/pyproject.toml"]


def test_with_a_lock_uv_installs_them_all(root):
    (root / "uv.lock").touch()
    found = read_project(root)
    assert creation(root, found, uv="uv", with_=("test",)) == [["uv", "sync", "--all-packages", "--group", "test"]]
    assert creation(root, found, uv="uv", itself=False) == [["uv", "sync", "--all-packages", "--no-install-workspace"]]


def test_one_that_is_compiled_says_so(root):
    _package(root / "plugins" / "fast", backend="maturin")
    assert read_project(root).compiles


def test_packages_side_by_side_can_each_be_installed(tmp_path):
    for name in ("radio", "tools/plots"):
        _package(tmp_path / name)
    with (tmp_path / "radio" / "pyproject.toml").open("a") as file:
        file.write('[project.optional-dependencies]\ntest = ["pytest"]\n[dependency-groups]\ndev = ["ruff"]\n')
    assert read_project(tmp_path) is None
    found = packages_side_by_side(tmp_path)
    assert found.choices == ("radio", "tools/plots") and found.suggested == ()
    assert creation(tmp_path, found, uv="uv", with_=("radio",))[1][5:] == ["-e", "radio[test]", "--group", "radio/pyproject.toml:dev"]
    assert creation(tmp_path, found, uv=None, with_=("tools/plots",))[1][5:] == ["-e", "tools/plots"]
    assert len(creation(tmp_path, found, uv="uv")) == 1
    (tmp_path / "requirements.txt").touch()
    assert packages_side_by_side(tmp_path) is None


def test_a_neighbour_that_is_needed_comes_from_the_folder(tmp_path):
    for name in ("radio", "plots", "core", "other"):
        _package(tmp_path / name)
    (tmp_path / "core" / "pyproject.toml").write_text('[project]\nname = "My.Core"\nversion = "1"\n')
    for name, needs in (("radio", '["plots>=1", "numpy"]'), ("plots", '["my_core ; python_version > \'3\'"]')):
        (tmp_path / name / "pyproject.toml").write_text(f'[project]\nname = "{name}"\nversion = "1"\ndependencies = {needs}\n')
    found = packages_side_by_side(tmp_path)
    assert creation(tmp_path, found, uv="uv", with_=("radio",))[1][5:] == ["-e", "radio", "-e", "plots", "-e", "core"]
