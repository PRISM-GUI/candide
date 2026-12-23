"""The Monitor panel of the window."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.usage import Alert, Program


@pytest.fixture
def window(tmp_path):
    window = build_window(open_workspace(tmp_path))
    window.core.monitor.stop()
    yield window
    window.close()


def _program(pid, name, **more):
    program = Program(pid, 0.0, name, memory=5_000_000, peak_memory=9_000_000, **more)
    program.samples.extend([(0.0, 0.0, 1_000_000), (60.0, 50.0, 5_000_000)])
    return program


def test_the_panel_lists_the_programs_and_draws_the_chosen_one(window, monkeypatch):
    listed = [_program(7, "ninja", processes=3, busiest="cc1plus"), _program(8, "clangd"), _program(9, "meson test", ended=0.0)]
    monkeypatch.setattr(window.core.monitor, "programs", lambda: list(listed))
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._monitor._read([]))
        app.wait_until(lambda: window.mo_source.row_count() == 3)
        assert [window.mo_source.cell_text(0, col) for col in range(6)] == ["ninja", "0%", "5 MB", "9 MB", "3", "mostly cc1plus"]
        assert window.mo_source.cell_text(2, 5).startswith("ended ")
        window.mo_rows.selection = [1]
        app.wait_until(lambda: window.mo_title.value == "clangd")
        assert window._monitor._menu() is not None
        listed.insert(0, _program(10, "gcc"))  # the chosen one stays the chosen one
        window._post(lambda: window._monitor._read([]))
        app.wait_until(lambda: list(window.mo_rows.selection) == [2])
        assert window.mo_title.value == "clangd"
        listed.pop(2)
        window._post(lambda: window._monitor._read([]))
        app.wait_until(lambda: window.mo_title.value == "Candide and its programs")


def test_an_alert_shows_and_is_told(window, monkeypatch):
    told = []
    monkeypatch.setattr(window._news, "tell", lambda *said, **_more: told.append(said))
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._monitor._read([Alert(7, "ninja uses a lot of memory", "It uses 20 GB.")]))
        app.wait_until(lambda: "ninja uses a lot" in window.status.value)
        assert told == [("monitor", "monitor", "ninja uses a lot of memory", "It uses 20 GB.")]
