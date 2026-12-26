import os

import pytest

from candide.core.python_checks import is_a_guess, names_a_module, uses_a_type_checker


@pytest.mark.parametrize(
    ("name", "text", "uses"),
    [
        ("pyproject.toml", "[project]\nname = 'x'\ndependencies = ['mypy']\n", False),
        ("pyproject.toml", "[tool.ruff]\nline-length = 100\n", False),
        ("pyproject.toml", "[tool.basedpyright]\ntypeCheckingMode = 'basic'\n", True),
        ("pyproject.toml", "[tool.mypy]\nstrict = true\n", True),
        ("pyproject.toml", "tool = 3\n", False),
        ("pyproject.toml", "[tool.mypy\n", False),
        ("pyrightconfig.json", "{}", True),
        ("setup.cfg", "[metadata]\nname = x\n", False),
        ("setup.cfg", "[mypy]\nstrict = true\n", True),
    ],
)
def test_a_project_uses_a_type_checker_when_it_configures_one(tmp_path, name, text, uses):
    assert not uses_a_type_checker(tmp_path)
    (tmp_path / name).write_text(text)
    assert uses_a_type_checker(tmp_path) == uses


def test_what_a_loosely_typed_object_may_hold_is_a_guess():
    assert is_a_guess('Cannot access attribute "size" for class "ConfigSection"')
    assert not is_a_guess('"arrray" is not a known attribute of module "numpy"')
    assert is_a_guess('Argument expression after ** must be a mapping with a "str" key type')
    assert not is_a_guess('Argument missing for parameter "b"')


def test_a_configuration_that_is_too_large_or_no_file_of_the_project_is_not_read(tmp_path):
    asks = "[tool.mypy]\nstrict = true\n"
    root = tmp_path / "project"
    root.mkdir()
    (root / "pyproject.toml").write_text(asks + "#" * (1 << 20))
    assert not uses_a_type_checker(root)

    (tmp_path / "outside.toml").write_text(asks)
    (root / "pyproject.toml").unlink()
    (root / "pyproject.toml").symlink_to(tmp_path / "outside.toml")
    assert not uses_a_type_checker(root)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes here")
@pytest.mark.timeout(10)
def test_a_pipe_in_place_of_a_configuration_does_not_wait(tmp_path):
    os.mkfifo(tmp_path / "setup.cfg")
    assert not uses_a_type_checker(tmp_path)



def test_a_module_of_the_project_that_another_import_loads_is_no_unknown_attribute():
    said = '"facts" is not a known attribute of module "pack.core"'
    assert names_a_module(said, ["src/pack/core/facts.py"]) and names_a_module(said, ["pack/core/facts/__init__.py"])
    assert not names_a_module(said, ["pack/facts.py", "unpack/core/facts.pyi", "backpack/core/facts.py"])
    assert not names_a_module('"facts" is not defined', ["pack/core/facts.py"])
