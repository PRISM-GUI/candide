"""Renaming a Python file with the real language server, started for the occasion."""

import pathlib
import shutil
import sys

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

_FOLDERS = f"{pathlib.Path(sys.executable).parent}"
pytestmark = pytest.mark.skipif(
    not (shutil.which("basedpyright-langserver") or shutil.which("basedpyright-langserver", path=_FOLDERS)),
    reason="needs basedpyright",
)


@pytest.mark.timeout(60)
def test_the_imports_of_a_renamed_file_and_folder(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/__init__.py").write_text("")
    (tmp_path / "pkg/a.py").write_text("def f():\n    return 1\n")
    (tmp_path / "pkg/user.py").write_text("from .a import f\n")
    (tmp_path / "main.py").write_text("from pkg.a import f\nimport pkg.a\n\nprint(f(), pkg.a.f())\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=50) as app:
            window._post(lambda: window._moves.rename("pkg/a.py", "pkg/n.py"))
            app.wait_until(lambda: window.status.value.startswith("Renamed"), 25)
            assert window.status.value == "Renamed to pkg/n.py, and in 2 files"
            assert (tmp_path / "pkg/user.py").read_text() == "from .n import f\n"
            assert (tmp_path / "main.py").read_text() == "from pkg.n import f\nimport pkg.n\n\nprint(f(), pkg.n.f())\n"

            window._post(lambda: window._moves.rename("pkg", "lib"))
            app.wait_until(lambda: window.status.value.startswith("Renamed to lib"), 25)
            assert (tmp_path / "main.py").read_text() == "from lib.n import f\nimport lib.n\n\nprint(f(), lib.n.f())\n"
    finally:
        window.close()
