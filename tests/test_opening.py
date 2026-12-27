"""What a window does not wait for when it opens."""

import subprocess
import sys

import prism

from candide.app import build_window
from candide.core.core import open_workspace

SLOW = ("acp", "copier", "jinja2", "mcp", "numpy", "IPython", "lsprotocol", "pygls", "docutils")


def test_the_window_imports_nothing_slow_that_it_may_never_use():
    asked = f"import sys, candide.__main__, candide.app; print([name for name in {SLOW} if name in sys.modules])"
    assert subprocess.run([sys.executable, "-c", asked], capture_output=True, text=True, check=True).stdout == "[]\n"


def test_reading_every_file_waits_for_the_window(tmp_path):
    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path, opening=True)
    window = build_window(core)
    try:
        assert not core.settled.is_set() and core.module_map.partial
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: not core.module_map.partial, 10)
            assert core.module_map.uses() == [("a.py", "b.py")]
    finally:
        window.close()


def test_one_closed_before_it_was_shown_leaves_nothing_waiting(tmp_path):
    window = build_window(open_workspace(tmp_path, opening=True))
    window.close()
