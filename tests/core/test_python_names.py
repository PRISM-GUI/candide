import pytest

from candide.core.edits import apply_edits
from candide.core.python_names import string_edits

_FILES = {"pkg/__init__.py": "", "pkg/a.py": "def f(): pass\nclass C: pass\n", "a.py": "f = 1\n"}


def _user(text, old="pkg/a.py", new="lib/n.py", path="test_it.py"):
    files = _FILES | {path: text}
    edits, left = string_edits(files, files.get, old, new)
    assert {edit.path for edit in edits} <= {path}
    return apply_edits(text, edits), left


@pytest.mark.parametrize(
    "before, after",
    [
        ('mock.patch("pkg.a.f")\n', 'mock.patch("lib.n.f")\n'),
        ("é = 'é', patch('pkg.a.C.method', 'pkg.a')\n", "é = 'é', patch('lib.n.C.method', 'lib.n')\n"),
        ('entry("pkg.a:f")\n', 'entry("lib.n:f")\n'),
        ('x = "pkg"\ny = "pkg.b.f"\nz = "a.py", "see pkg.a.f"\n', None),
    ],
)
def test_a_module_in_a_string(before, after):
    assert _user(before) == (after or before, [])


def test_one_that_names_nothing_known_in_the_module_is_said():
    assert _user('patch("pkg.a.gone")\n') == ('patch("pkg.a.gone")\n', ["test_it.py"])
    assert _user('patch("pkg.a")\n', new="my-lib/a.py") == ('patch("pkg.a")\n', ["test_it.py"])


def test_a_module_at_the_top():
    text = 'patch("a.f")\nopen("a.py")\nx = "a"\n'
    assert _user(text, old="a.py", new="n.py") == ('patch("n.f")\nopen("a.py")\nx = "a"\n', [])


def test_a_pyproject():
    text = """
# "pkg.a:f"
[project.scripts]
tool = "pkg.a:f"
[tool.ruff.lint.per-file-ignores]
"pkg/a.py" = ["E1"]
[[tool.mypy.overrides]]
module = ["pkg.a", 'pkg.b']
name = "a"
"""
    after = """
# "pkg.a:f"
[project.scripts]
tool = "lib.n:f"
[tool.ruff.lint.per-file-ignores]
"lib/n.py" = ["E1"]
[[tool.mypy.overrides]]
module = ["lib.n", 'pkg.b']
name = "a"
"""
    assert _user(text, path="pyproject.toml") == (after, [])


def test_a_setup_cfg():
    text = "[options.entry_points]\nconsole_scripts =\n    tool = pkg.a:f\n"
    assert _user(text, path="setup.cfg") == (text.replace("pkg.a", "lib.n"), [])


def test_a_folder():
    assert _user('patch("pkg.a.f")\n', old="pkg", new="lib") == ('patch("lib.a.f")\n', [])
