"""The Monitor panel of the window."""

import prism
import pytest

from candide.app import build_window
from candide.core import processes
from candide.core.core import open_workspace
from candide.core.usage import Alert, Peak, Program
from candide.plugins.monitor import _peak_fact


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
    listed = [_program(7, "ninja", processes=3, busiest="cc1plus", disk=12_000_000), _program(8, "clangd"), _program(9, "meson test", ended=0.0)]
    monkeypatch.setattr(window.core.monitor, "programs", lambda: list(listed))
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._monitor._read([]))
        app.wait_until(lambda: window.mo_source.row_count() == 3)
        assert [window.mo_source.cell_text(0, col) for col in range(7)] == ["ninja", "0%", "5 MB", "9 MB", "12 MB", "3", "mostly cc1plus"]
        assert window.mo_source.cell_text(2, 6).startswith("ended ")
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


def test_a_program_that_runs_is_debugged_and_profiled_from_its_row(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window.core.monitor, "programs", lambda: [_program(7, "sensor")])
    monkeypatch.setattr(window._debug, "start", lambda language, command, args: asked.append((language.name, command, args)))
    monkeypatch.setattr(processes, "running", lambda _root: [processes.Running(7, ["./sensor", "-v"], 0.0)])
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._monitor._read([]))
        app.wait_until(lambda: window.mo_source.row_count() == 1)
        window.mo_rows.selection = [0]
        app.wait_until(lambda: "Debug it" in (window._monitor._menu() or []))
        window._post(lambda: window._monitor._choose("Debug it"))
        app.wait_until(lambda: asked == [("cpp", "debug.running", {"pid": 7})])
        monkeypatch.setattr(window._profile, "_run", lambda command, **args: asked.append((command, args)))
        window._post(lambda: window._monitor._choose("Profile it for ten seconds"))
        app.wait_until(lambda: asked[1:] == [("run.profile_running", {"pid": 7})])
        window.core.commands.run("window.debug_running")
        app.wait_until(lambda: [label for label, _action in window._quick.choices or []] == ["sensor -v  (7)"])


def test_an_alert_shows_and_is_told(window, monkeypatch):
    told = []
    monkeypatch.setattr(window._news, "tell", lambda *said, **_more: told.append(said))
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._monitor._read([Alert(7, "ninja uses a lot of memory", "It uses 20 GB.")]))
        app.wait_until(lambda: "ninja uses a lot" in window.status.value)
        assert told == [("monitor", "monitor", "ninja uses a lot of memory", "It uses 20 GB.")]


def test_the_peaks_over_the_days_are_a_chart_of_one_program(window, monkeypatch):
    for memory in (5, 7):
        window.core.facts.record("monitor", [_peak_fact("ninja", Peak(0, 60, 150.0, memory * 10**6)), _peak_fact("clangd", Peak(0, 60))])
    monkeypatch.setattr(window.core.monitor, "programs", lambda: [_program(7, "ninja", ended=0.0)])
    with prism.headless(window, timeout=10) as app:
        window._post(lambda: window._monitor._read([]))
        app.wait_until(lambda: window.mo_source.row_count() == 1)
        window.mo_rows.selection = [0]
        app.wait_until(lambda: window._monitor._menu() == ["Its peaks over the days"])
        window._post(lambda: window._monitor._choose("Its peaks over the days"))
        app.wait_until(lambda: window.tr_title.value == "ninja" and window.tr_rows_source.row_count() == 2)
        assert window.tr_rows_source.cell_text(0, 1) == "7" and window.tr_in_detail.value
