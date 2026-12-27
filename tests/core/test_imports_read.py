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


def test_a_long_chain_of_files_ends(tmp_path):
    for number in range(100):
        (tmp_path / f"m{number}.py").write_text(f"import m{number + 1}\nimport needed{number}\n")
    assert 20 < len(imported(["import m0"], [tmp_path])) < 40
