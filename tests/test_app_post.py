"""What is posted to the window from another thread."""

import threading

import prism

from candide.app import build_window
from candide.core.core import open_workspace


def test_a_call_comes_after_the_values_its_thread_has_set(tmp_path):
    """Also when the window was already about to run what was posted before."""
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            busy, go, seen = threading.Event(), threading.Event(), []
            window._post(lambda: (busy.set(), go.wait(20)))
            assert busy.wait(20)
            window._post(lambda: seen.append("before"))
            window.pk_name.value = "numpy"
            window._post(lambda: seen.append(window.pk_name.value))
            go.set()
            app.wait_until(lambda: len(seen) == 2, 20)
            assert seen == ["before", "numpy"]
    finally:
        window.close()
