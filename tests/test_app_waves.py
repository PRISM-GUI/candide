"""The window on an FPGA project: Simulate, the Waves tab, the Tests panel. The simulator is a fake one."""

import os

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.waves_tab import WAVES_KEY
from conftest import write_program
from plugins.test_fpga import BENCH, GHDL, OTHER

pytestmark = pytest.mark.skipif(not prism.has_terminal, reason="the terminal draws the waves")
FAILED = "test/counter_tb.vhd:2:5:@5ns:(assertion error): expected 6, got 5"


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "ghdl", GHDL)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    root = tmp_path / "project"
    (root / "test").mkdir(parents=True)
    (root / "counter.vhd").write_text("")
    (root / "test/counter_tb.vhd").write_text(BENCH)
    (root / "fpga.toml").write_text('top = "counter"\nsources = ["*.vhd"]\ntests = ["test/*.vhd"]\n')
    Trust().trust(root)
    return root


@pytest.fixture
def window(project):
    window = build_window(open_workspace(project))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _simulated(window):
    number = window._waves._number
    window.app.press_keys(["F5"])
    window.app.wait_until(lambda: window._waves._number > number and window._waves._terminal is not None, 20)
    window.app.wait_until(lambda: "count" in window._waves._terminal.text, 20)
    return window._waves


def _names(waves):
    return [row.signal.path for row in waves.view.rows]


def test_simulate_shows_the_waves(window):
    waves = _simulated(window)
    assert window.current_file.value == WAVES_KEY
    assert _names(waves) == ["counter_tb.clk", "counter_tb.count", "counter_tb.dut.state"]
    text = waves._terminal.text
    assert "counting" in text and "0 ns" in text and "\u2587" in text
    assert window.wv_note.value == "counter_tb"


def test_the_clicked_time_gives_the_values(window):
    waves = _simulated(window)
    left = waves._size[0] - waves._room
    window._post(lambda: waves.hear(f"\x1b[<0;{left + 1};3M\x1b[<0;{left + 1};3m".encode()))
    window.app.wait_until(lambda: waves.view.cursor == 0, 5)
    assert waves.view.selected == 1
    window._post(lambda: waves.hear(b"\x1b[C"))  # Right: the change of count
    window.app.wait_until(lambda: waves.view.cursor == 5_000_000, 5)
    window.app.wait_until(lambda: "5 ns" in waves._terminal.text, 5)


def test_a_failed_test_bench_opens_at_the_failure(window, project):
    (project / "said__elab_run").write_text(FAILED)
    window._post(window._tests.run)
    window.app.wait_until(lambda: window.current_file.value == WAVES_KEY, 20)
    window.app.wait_until(lambda: window._waves.view.cursor == 5_000_000, 20)
    assert "failed" in window.wv_note.value
    assert window._tests._known()["counter_tb"].result == "FAIL"
    assert window._tests._known()["counter_tb"].failed_at == ("test/counter_tb.vhd", 1)


def test_what_was_chosen_stays_for_the_next_run(window):
    waves = _simulated(window)
    tree = window.wv_source
    window._post(lambda: waves._toggle(waves.waves.signals[0], False))
    window._post(lambda: waves._zoom(2))
    window._post(lambda: setattr(window.wv_radix, "value", "bin"))
    window.app.wait_until(lambda: waves.view.rows[0].radix == "bin", 5)
    scale = waves.view.scale
    _simulated(window)
    window.app.wait_until(lambda: waves.view.rows[0].signal.trace is waves.waves.signals[1].trace, 10)
    assert _names(waves) == ["counter_tb.count", "counter_tb.dut.state"]
    assert (waves.view.scale, waves.view.rows[0].radix) == (scale, "bin")
    assert [tree.checked(tree._ids[("counter_tb", name)]) for name in ("clk", "count")] == [False, True]


def test_what_does_not_compile_shows_the_problems(window, project):
    (project / "said_m").write_text('counter.vhd:3:4:error: no declaration for "x"')
    revealed = []
    window._reveal_panel = revealed.append
    window.app.press_keys(["F5"])
    window.app.wait_until(lambda: "problems" in revealed, 20)
    assert WAVES_KEY not in window.open_files.to_list()


def test_the_shown_files_bench_is_the_one_simulated(window, project):
    (project / "test/other_tb.vhd").write_text(OTHER)
    window._post(lambda: window._open("test/other_tb.vhd"))
    window.app.wait_until(lambda: window.current_path == "test/other_tb.vhd", 10)
    window.app.press_keys(["F5"])
    window.app.wait_until(lambda: window._waves._bench == "other_tb", 20)


def test_a_new_test_bench_is_in_the_tests_panel(window, project):
    window.app.wait_until(lambda: "counter_tb" in window._tests._known(), 10)
    (project / "test/other_tb.vhd").write_text(OTHER)
    window.app.wait_until(lambda: "other_tb" in window._tests._known(), 20)


def test_closing_the_tab_and_opening_it_again_shows_the_same_waves(window):
    waves = _simulated(window)
    window._post(lambda: window.open_files.erase(window.open_files.to_list().index(WAVES_KEY)))
    window.app.wait_until(lambda: WAVES_KEY not in window.open_files.to_list(), 5)
    window._post(waves.show)
    window.app.wait_until(lambda: window.current_file.value == WAVES_KEY, 5)
    assert "count" in waves._terminal.text


def test_the_tools_are_downloaded_only_after_a_yes(window, monkeypatch):
    from candide.core import fpga_tools

    release = fpga_tools.Release("https://github.com/YosysHQ/oss-cad-suite-build/releases/download/x/y.tgz", 682_000_000, "a" * 64)
    installed = []
    monkeypatch.setattr(fpga_tools, "latest", lambda: release)
    monkeypatch.setattr(fpga_tools, "install", lambda release, said, stopped: (said("Unpacking"), installed.append(release)))
    window._post(window._setup._suite.ask)
    window.app.wait_until(lambda: window.tm_confirm.open, 10)
    question = window.tm_confirm_text.value
    assert release.url in question and "682 MB" in question and str(fpga_tools.suite_dir()) in question
    window._post(lambda: window._terminals.answered(False))
    window.app.wait_until(lambda: not window.tm_confirm.open, 10)
    assert installed == []
    window._post(window._setup._suite.ask)
    window.app.wait_until(lambda: window.tm_confirm.open, 10)
    window._post(lambda: window._terminals.answered(True))
    window.app.wait_until(lambda: window.status.value == "The FPGA tools are installed", 10)
    assert installed == [release]
