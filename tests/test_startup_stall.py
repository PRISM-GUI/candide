import time

import pytest

prism = pytest.importorskip("prism")

from candide.app import build_window
from candide.core.core import open_workspace


def test_a_call_posted_after_a_file_was_opened_before_the_loop_runs_at_once(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    window._open("a.py")
    ran = []
    try:
        with prism.headless(window, timeout=40) as app:
            started = time.monotonic()
            window._post(lambda: ran.append(time.monotonic()))
            app.wait_until(lambda: ran, 30)
            assert ran[0] - started < 0.5
    finally:
        window.close()
