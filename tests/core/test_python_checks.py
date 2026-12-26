import pytest

from candide.core.python_checks import is_a_guess, uses_a_type_checker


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
    assert not is_a_guess('Argument missing for parameter "b"')
