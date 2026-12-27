import subprocess
import sys

import pytest

from candide.core.imports_read import imported


@pytest.mark.parametrize(
    "text, found",
    [
        ("import numpy as np, os\nfrom scipy.stats import poisson\nfrom . import own", ("numpy", "scipy")),
        ("def later():\n    import plotly\n", ()),
        ("try:\n    import tqdm\nexcept ImportError:\n    tqdm = None\n", ()),
        ("try:\n    import yaml\nfinally:\n    pass\n", ("yaml",)),
        ("if True:\n    import pandas\n", ("pandas",)),
        ("import numpy\nx = await go()\n", ("numpy",)),
        ("import numpy\nthis is no Python", ()),
        ("import a\0b", ()),
        ("(" * 5000, ()),
    ],
    ids=["plain", "in a function", "does without", "try", "if", "a cell", "no Python", "a zero", "deep"],
)
def test_what_a_program_imports(tmp_path, text, found):
    assert imported([text], [tmp_path]) == found


def test_the_files_beside_it_are_read_too(tmp_path):
    (tmp_path / "figures.py").write_text("import matplotlib.pyplot\nimport links\nimport figures\n")
    (tmp_path / "links.py").write_text("import figures, plotly\n")
    (tmp_path / "own").mkdir()
    assert sorted(imported(["import figures", "import own, numpy"], [tmp_path])) == ["matplotlib", "numpy", "plotly"]


def _written(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


@pytest.mark.parametrize("asked", ["import laws.terms.flux", "from laws.terms import flux", "from laws.terms.flux import calc"])
def test_a_module_inside_a_package_is_read_with_the_packages_around_it(tmp_path, asked):
    _written(tmp_path, {"laws/__init__.py": "import h5py", "laws/terms/__init__.py": "import numba", "laws/terms/flux.py": "import numexpr", "laws/other.py": "import torch"})
    assert sorted(imported([asked], [tmp_path])) == ["h5py", "numba", "numexpr"]


def test_what_a_package_imports_from_itself_is_read(tmp_path):
    _written(tmp_path, {
        "laws/__init__.py": "from . import grid\nfrom .terms import flux", "laws/grid.py": "import numpy",
        "laws/terms/__init__.py": "", "laws/terms/flux.py": "from ..tools import calc", "laws/tools.py": "import numexpr",
    })  # fmt: skip
    assert sorted(imported(["import laws"], [tmp_path])) == ["numexpr", "numpy"]


def test_nothing_above_the_folders_is_read(tmp_path):
    _written(tmp_path, {"secret.py": "import private", "own/pack/__init__.py": "from ...secret import x\nfrom .......secret import y"})
    assert imported(["import pack"], [tmp_path / "own"]) == ()


def test_a_long_chain_of_files_ends(tmp_path):
    for number in range(100):
        (tmp_path / f"m{number}.py").write_text(f"import m{number + 1}\nimport needed{number}\n")
    assert 20 < len(imported(["import m0"], [tmp_path])) < 70


def test_the_doubtful_strings_of_the_code_that_is_read_are_not_said_in_the_terminal(tmp_path):
    """Python warns of them while it compiles; Candide's start turns that off for the files of others."""
    code = "import sys, warnings; from candide import __main__\ntry: __main__.main(['--background'])\nexcept SystemExit: pass\n"
    code += "from candide.core.imports_read import imported; print(imported([r\"import numpy; x = '\\p'\"], []))"
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert ran.stdout.strip() == "('numpy',)" and "SyntaxWarning" not in ran.stderr
