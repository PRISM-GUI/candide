import pytest

from candide.core.uses_prism import imports_prism, uses_prism


@pytest.mark.parametrize(
    "name, text, uses",
    [
        ("meson.build", "project('app', 'cpp')\nprism = dependency('prism', fallback: 'prism')\n", True),
        ("meson.build", "project('prism', 'cpp')\n", True),
        ("meson.build", "project('app', 'cpp')\nfmt = dependency('fmt')\n", False),
        ("CMakeLists.txt", "find_package(prism REQUIRED)\n", True),
        ("CMakeLists.txt", "project(prisms)\n", False),
        ("pyproject.toml", 'dependencies = ["prism-gui>=0.1.17"]\n', True),
        ("pyproject.toml", 'dependencies = ["prismatic"]\n', False),
        ("requirements.txt", "numpy\nprism-gui\n", True),
        ("subprojects/prism.wrap", "[wrap-git]\n", True),
    ],
)
def test_a_project_says_it_needs_prism(tmp_path, name, text, uses):
    (tmp_path / name).parent.mkdir(exist_ok=True)
    (tmp_path / name).write_text(text)
    assert uses_prism(tmp_path, [name]) is uses


def test_a_python_file_imports_it():
    assert imports_prism("import sys\nimport prism\n") and imports_prism("from prism import field\n")
    assert not imports_prism("import prismatic\n# import prism\n")
