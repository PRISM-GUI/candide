import time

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


def test_a_setup_py_entry_point():
    text = "setup(packages=['pkg'], entry_points={'console_scripts': ['tool = pkg.a:f', 'other=pkg.b:g']}, x='pkg.a')\n"
    assert _user(text, path="setup.py") == (text.replace("pkg.a", "lib.n"), [])


@pytest.mark.parametrize("path", [".github/workflows/ci.yml", ".gitlab-ci.yml", "tox.ini", "sub/.circleci/config.yml"])
def test_the_commands_of_a_ci_file(path):
    text = "run: |\n  # python -m pkg.a\n  python -m pkg.a --cov=pkg.a pkg/a.py ./pkg/a.py other/pkg/a.py\n  pkg.a:f pkg.ab x-pkg.a\n"
    after = "run: |\n  # python -m pkg.a\n  python -m lib.n --cov=lib.n lib/n.py lib/n.py other/pkg/a.py\n  lib.n:f pkg.ab x-pkg.a\n"
    assert _user(text, path=path) == (after, [])


def test_a_module_run_by_its_one_word():
    text = "run: python -m a && a b.a\n"
    assert _user(text, old="a.py", new="n.py", path=".github/workflows/ci.yml") == ("run: python -m n && a b.a\n", [])


def test_a_markdown_page():
    text = "# `pkg.a`\n\nSee [it](../pkg/a.py) and pkg/a.py. Call `pkg.a.f()`, or pkg.a. Not a.py, e.g. https://x.org/pkg/a.py\n\n```\nfrom pkg.a import f\n```\n"
    after = "# `lib.n`\n\nSee [it](../lib/n.py) and lib/n.py. Call `lib.n.f()`, or lib.n. Not a.py, e.g. https://x.org/pkg/a.py\n\n```\nfrom lib.n import f\n```\n"
    assert _user(text, path="docs/use.md") == (after, [])
    assert _user(text, path="CHANGELOG.md") == (text, [])


def test_what_a_page_says_in_parts_is_said():
    text = "`from pkg import a, b`\n"
    assert _user(text, path="docs/use.md") == (text, ["docs/use.md"])
    assert _user("`from pkg import b`\n", path="docs/use.md") == ("`from pkg import b`\n", [])
    assert _user("`pkg.a.gone`\n", path="docs/use.md") == ("`pkg.a.gone`\n", ["docs/use.md"])


def test_a_folder_in_a_page():
    assert _user("in pkg/ and `pkg/a.py`, pkg.a.f\n", old="pkg", new="lib", path="README.md") == ("in lib/ and `lib/a.py`, lib.a.f\n", [])


@pytest.mark.parametrize("line", ["a" * 200_000, "a." * 100_000, "a/" * 100_000, "-m " * 60_000, "from a " * 30_000, "pkg.a " + "from a import " * 20_000, "-" * 200_000, "'a=" * 60_000])
@pytest.mark.parametrize("path", ["README.md", "tox.ini", "setup.py"])
def test_a_page_made_to_be_slow_is_not(path, line):
    started = time.process_time()
    _user(f"pkg.a\n{line}\n", path=path)
    assert time.process_time() - started < 3
