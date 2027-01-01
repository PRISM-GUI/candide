"""Which Python files run as a part of their package."""

import subprocess
import sys

import pytest

from candide.core.run_as_module import as_module, package_root

RELATIVE = "from . import said\nprint(said, __name__)\n"


@pytest.mark.parametrize(
    ("path", "text", "name", "folder"),
    [
        ("app.py", RELATIVE, None, ""),  # in no folder
        ("pkg/app.py", "import os\n", None, ""),
        ("pkg/app.py", '"""from . import a"""\n', None, ""),
        ("pkg/app.py", "from . import (\n", None, ""),
        ("pkg/__init__.py", RELATIVE, None, ""),
        ("my-scripts/app.py", RELATIVE, None, ""),
        ("pkg/app.py", "try:\n    from .a import b\nexcept ImportError:\n    from a import b\n", None, ""),
        ("pkg/app.py", "if typing.TYPE_CHECKING:\n    from .a import b\n", None, ""),
        ("pkg/app.py", RELATIVE, "pkg.app", "."),
        ("src/pkg/app.py", RELATIVE, "pkg.app", "src"),
        ("src/pkg/tools/app.py", "def f():\n    from ..core import a\n", "pkg.tools.app", "src"),
        ("loose/app.py", RELATIVE, "loose.app", "."),  # no __init__.py: a package all the same
        ("a/app.py", "from ... import b\n", None, ""),  # above the project
    ],
    ids=range(13),
)
def test_the_module_of_a_file(tmp_path, path, text, name, folder):
    for package in ("pkg", "src/pkg", "src/pkg/tools"):
        (tmp_path / package).mkdir(parents=True, exist_ok=True)
        (tmp_path / package / "__init__.py").touch()
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text(text)
    module = as_module(tmp_path, path)
    assert (module and (module.name, module.folder)) == (name and (name, tmp_path / folder))


@pytest.mark.parametrize(
    ("path", "says", "root"),
    [
        ("rainfall/report.py", True, "."),  # a package: `import rainfall` needs the project's folder
        ("rainfall/report.py", False, "."),  # no `__init__.py`, and imported by its name all the same
        ("src/rainfall/report.py", True, "src"),
        ("src/rainfall/report.py", False, "src"),
        ("rainfall/deep/report.py", True, None),  # simplify: `deep` says it is no package
        ("app.py", True, None),  # in no folder
    ],
)
def test_the_folder_that_makes_a_files_own_package_importable(tmp_path, path, says, root):
    for package in ("rainfall", "src/rainfall"):
        (tmp_path / package).mkdir(parents=True, exist_ok=True)
        if says:
            (tmp_path / package / "__init__.py").touch()
    assert package_root(tmp_path, path) == (tmp_path / root if root else None)


def test_python_runs_it(tmp_path):
    (tmp_path / "src/pkg").mkdir(parents=True)
    (tmp_path / "src/pkg/__init__.py").write_text("said = 'hello'\n")
    (tmp_path / "src/pkg/app.py").write_text(RELATIVE)
    module = as_module(tmp_path, "src/pkg/app.py")
    ran = subprocess.run([sys.executable, "-m", module.name], cwd=tmp_path, env=module.importable({}), capture_output=True, text=True)
    assert ran.stdout == "hello __main__\n", ran.stderr
    assert module.importable({"PYTHONPATH": "built"})["PYTHONPATH"].startswith("built")
