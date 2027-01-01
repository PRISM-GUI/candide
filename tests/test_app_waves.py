"""The window on an FPGA project: Simulate, the Waves tab, the Tests panel. The simulator is a fake one."""

import os

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.core.waves_kept import WavesKept
from candide.core.waves_view import View
from candide.ui.waves_tab import WAVES_KEY
from conftest import write_program
from plugins.test_fpga import BENCH, GHDL, OTHER, WAVES, says_from_now_on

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


def _drawn(window) -> set[str]:
    """The names of the lines given to the plot."""
    return {line.said["name"] for line in window._waves._lines}


def _simulated(window):
    number = window._waves._number
    window.app.press_keys(["F5"])
    window.app.wait_until(lambda: window._waves._number > number, 20)
    window.app.wait_until(lambda: "count" in _drawn(window), 20)
    return window._waves


def _names(waves):
    return [row.signal.path for row in waves.view.rows]


def test_simulate_shows_the_waves(window):
    waves = _simulated(window)
    assert window.current_file.value == WAVES_KEY
    assert _names(waves) == ["counter_tb.clk", "counter_tb.count", "counter_tb.dut.state"]
    window.app.wait_until(lambda: {"clk", "counter_tb", "counter_tb.dut"} <= _drawn(window), 5)
    assert window.wv_open.text == "counter_tb \u25be" and window.wv_note.value == ""


def _line(waves, name):
    return next(at for at, line in enumerate(waves._lines) if line.said["name"] == name)


def test_the_cursor_goes_from_change_to_change_of_the_signal_picked(window):
    waves = _simulated(window)
    window.wv_plot.picked_row = _line(waves, "count")
    window.wv_plot.cursors = 0
    window.app.wait_until(lambda: (waves.view.selected, waves.view.cursor) == (1, 0), 5)
    window.wv_after.value += 1
    window.app.wait_until(lambda: waves.view.cursor == 5_000_000, 5)
    window.wv_before.value += 1
    window.app.wait_until(lambda: waves.view.cursor == 0, 5)


def test_a_time_out_of_sight_comes_in_sight(window):
    waves = _simulated(window)
    window._post(lambda: setattr(window.wv_plot, "x_range", (0, 1_000_000)))
    window._post(lambda: waves._go_to_time(5_000_000))
    window.app.wait_until(lambda: window.wv_plot.x_range == (4_500_000, 5_500_000), 5)
    window._post(lambda: waves._measure(5_000_000, 0))
    window._post(lambda: waves._chosen("Zoom between the Cursors"))
    window.app.wait_until(lambda: window.wv_plot.x_range == (0, 5_000_000), 5)
    window.wv_fit.value += 1
    window.app.wait_until(lambda: window.wv_plot.x_range == (0, waves.waves.end), 5)


def test_a_name_dragged_is_kept_where_it_was_put(window):
    waves = _simulated(window)
    window._post(lambda: waves._line_moved(_line(waves, "count"), _line(waves, "clk")))
    window.app.wait_until(lambda: _names(waves)[:2] == ["counter_tb.count", "counter_tb.clk"], 5)
    assert [line.said["name"] for line in waves._lines][:3] == ["counter_tb", "count", "clk"]


def test_a_signal_has_its_colour_and_is_drawn_as_a_curve(window):
    waves = _simulated(window)
    window._post(lambda: waves._select(1))
    window._post(lambda: waves._chosen("Draw as a Curve"))
    window._post(lambda: waves._color("counter_tb.count", "#d66ba0"))
    window.app.wait_until(lambda: (waves.view.rows[1].curve, waves.view.rows[1].color) == (True, "#d66ba0"), 5)
    assert "Draw Its Values" in waves._offered()
    said = waves._lines[_line(waves, "count")].said
    assert (said["curve"], said["color"]) == (True, "#d66ba0")
    assert "Less Tall" not in waves._offered()
    for _ in range(3):
        window._post(lambda: waves._chosen("Taller"))
    window.app.wait_until(lambda: waves._lines[_line(waves, "count")].said["rows"] == 24, 5)
    assert "Taller" not in waves._offered()
    window._post(lambda: waves._chosen("Less Tall"))
    window.app.wait_until(lambda: waves._lines[_line(waves, "count")].said["rows"] == 12, 5)


def test_the_space_between_the_waves_is_chosen_and_kept(window):
    waves = _simulated(window)
    settings = window.core.settings
    for now in (6, 12):
        window._post(lambda: waves._chosen("More Space between the Waves"))
        window.app.wait_until(lambda now=now: settings.current.wave_gap == now, 5)
    window._post(lambda: waves._chosen("Less Space between the Waves"))
    window.app.wait_until(lambda: settings.current.wave_gap == 6, 5)
    settings.set("wave_gap", 40)
    assert "More Space between the Waves" not in waves._offered()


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
    shown = window.wv_plot.x_range
    _simulated(window)
    window.app.wait_until(lambda: waves.view.rows[0].signal.trace is waves.waves.signals[1].trace, 10)
    assert _names(waves) == ["counter_tb.count", "counter_tb.dut.state"]
    assert (window.wv_plot.x_range, waves.view.rows[0].radix) == (shown, "bin")
    assert [tree.checked(tree._ids[("counter_tb", name)]) for name in ("clk", "count")] == [False, True]


def test_what_was_chosen_is_there_when_candide_opens_again(window, project):
    waves = _simulated(window)
    window._post(lambda: waves._toggle(waves.waves.signals[0], False))
    window._post(lambda: setattr(window.wv_radix, "value", "bin"))
    window.app.wait_until(lambda: waves.view.rows[0].radix == "bin", 5)
    chosen = [("counter_tb.count", "bin"), ("counter_tb.dut.state", "names")]

    def kept():
        return WavesKept(project / ".candide").rows("counter_tb", waves.waves)

    window.app.wait_until(lambda: [(row.signal.path, row.radix) for row in kept()] == chosen, 5)
    window._post(lambda: (setattr(waves, "view", View()), waves._not_read(""), waves._read()))
    window.app.wait_until(lambda: _names(waves) == ["counter_tb.count", "counter_tb.dut.state"], 10)


def test_the_next_time_a_signal_has_a_value(window):
    waves = _simulated(window)
    window._post(lambda: waves._select(2))
    window._post(lambda: waves._chosen("Go to a Value\u2026"))
    window.app.wait_until(lambda: window.quick_open.open, 5)
    assert "counting" in window._quick._labels
    window._post(lambda: window._quick.open_row(window._quick._labels.index("counting")))
    trace = waves.view.rows[2].signal.trace
    window.app.wait_until(lambda: waves.view.cursor == trace.times[trace.values.index("counting")], 5)


def test_a_right_click_offers_what_a_row_and_a_time_can_do(window):
    waves = _simulated(window)
    window._post(lambda: waves._select(1))
    window.app.wait_until(lambda: waves.view.selected == 1, 5)
    ways = ["Show as Decimal", "Show as Signed", "Show as Binary", "Show as Octal", "Show as Letters"]
    looks, places = ["Draw as a Curve", "Colour\u2026"], ["Move Up", "Move Down", "Remove"]
    whole = ["More Space between the Waves", "-", "Show the Whole Simulation"]
    assert waves._offered() == ["Go to Code", "Go to a Value\u2026", "-", *ways, "-", *looks, "-", *places, "-", *whole]
    waves._pointed = lambda: 1_000_000
    offered = waves._offered()
    assert offered[-5:] == ["Measure from Here", "-", *whole]
    window._post(lambda: [waves._chosen(label) for label in ("Show as Binary", "Move Up", "Measure from Here")])
    window.app.wait_until(lambda: waves.view.marker == 1_000_000, 5)
    assert _names(waves)[0] == "counter_tb.count" and (waves.view.rows[0].radix, waves.view.selected) == ("bin", 0)
    assert "Stop Measuring" in waves._offered()
    window._post(lambda: waves._chosen("Remove"))
    window.app.wait_until(lambda: _names(waves) == ["counter_tb.clk", "counter_tb.dut.state"], 5)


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
    assert "count" in _drawn(window)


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


COUNTER = "entity counter is\nend entity;\narchitecture a of counter is\n  signal state : bit;\nbegin\nend;\n"


def test_from_a_signal_in_the_code_to_its_waves_and_back(window, project):
    (project / "counter.vhd").write_text(COUNTER)
    waves = _simulated(window)
    assert "Show in Waves" in window._editor_menu_items()
    window._post(lambda: waves._toggle(waves.waves.signals[3], False))
    window.app.wait_until(lambda: "counter_tb.dut.state" not in _names(waves), 5)
    window._post(lambda: window._open("counter.vhd"))
    window.app.wait_until(lambda: window.current_path == "counter.vhd", 10)
    window._post(lambda: window._documents["counter.vhd"].set_caret(3, 10))
    window._post(lambda: window._editor_menu_choice("Show in Waves"))
    window.app.wait_until(lambda: window.current_file.value == WAVES_KEY, 10)
    assert waves.view.rows[waves.view.selected].signal.path == "counter_tb.dut.state"
    window._post(lambda: window._documents["counter.vhd"].set_caret(0, 0))
    window._post(lambda: waves._keys()["C"]())
    window.app.wait_until(lambda: window.current_path == "counter.vhd", 10)
    window.app.wait_until(lambda: window._documents["counter.vhd"].caret[0] == 3, 10)


def test_a_signal_the_code_does_not_name_says_so(window):
    waves = _simulated(window)
    window._post(lambda: waves._go_to_code(window.wv_source._ids[("counter_tb", "count")]))
    window.app.wait_until(lambda: window.status.value == "Where counter_tb.count is in the code is not known", 10)


def test_the_waves_of_a_file_are_shown_until_a_simulation(window, project):
    (project / "made.vcd").write_text(WAVES.replace("counter_tb", "elsewhere"))
    waves = window._waves
    window._post(lambda: window._see("made.vcd"))
    window.app.wait_until(lambda: window.wv_open.text == "made.vcd \u25be", 10)
    assert window.current_file.value == WAVES_KEY and _names(waves)[0] == "elsewhere.clk"
    (project / "made.vcd").write_text(WAVES.replace("counter_tb", "again"))
    window.app.wait_until(lambda: waves.waves is not None and waves.waves.signals[0].path == "again.clk", 20)
    window.app.press_keys(["F5"])
    window.app.wait_until(lambda: window.wv_open.text == "counter_tb \u25be", 20)
    assert list(waves._open.all()) == ["counter_tb", "made.vcd"]


def _pick(window, label, ask):
    window._post(ask)
    window.app.wait_until(lambda: window.quick_open.open and label in window._quick._labels, 10)
    window._post(lambda: window._quick.open_row(window._quick._labels.index(label)))


def _run_twice(window, project):
    """The second run counts to 6, not to 5."""
    waves = _simulated(window)
    says_from_now_on(project, WAVES.replace("b0101 $", "b0110 $"))
    _simulated(window)
    return waves


def test_the_run_before_is_shown_below_and_the_cursor_goes_to_the_first_difference(window, project):
    waves = _run_twice(window, project)
    _pick(window, "counter_tb, the run before", waves._pick_against)
    window.app.wait_until(lambda: waves.beside is not None, 10)
    window.app.wait_until(lambda: "1 of 4 signals differ, first counter_tb.count at 5 ns" in window.wv_note.value, 10)
    assert waves.view.cursor == 5_000_000 and window.wv_against.text == "Beside: counter_tb, the run before \u25be"
    window.app.wait_until(lambda: "  in counter_tb, the run before" in _drawn(window), 10)
    window.wv_plot.picked_row = _line(waves, "  in counter_tb, the run before")
    window.wv_plot.cursors = 0
    window.app.wait_until(lambda: (waves.view.selected, waves.view.cursor) == (1, 0), 5)
    window._post(waves._keys()["D"])
    window.app.wait_until(lambda: waves.view.cursor == 5_000_000, 5)
    window._post(lambda: waves._chosen("Stop Comparing"))
    window.app.wait_until(lambda: waves.beside is None and window.wv_against.text == "Compare \u25be", 10)


def test_a_new_run_is_compared_with_what_was_the_last_one(window, project):
    waves = _run_twice(window, project)
    _pick(window, "counter_tb, the run before", waves._pick_against)
    window.app.wait_until(lambda: waves.beside is not None and waves.beside.starts, 10)
    _simulated(window)
    window.app.wait_until(lambda: "all 4 signals are the same" in window.wv_note.value, 10)


def test_the_signals_that_differ_are_added(window, project):
    waves = _run_twice(window, project)
    window._post(lambda: waves._toggle(waves.view.rows[1].signal, False))
    _pick(window, "counter_tb, the run before", waves._pick_against)
    window.app.wait_until(lambda: waves.beside is not None, 10)
    assert "counter_tb.count" not in _names(waves)
    window._post(lambda: waves._chosen("Add What Differs"))
    window.app.wait_until(lambda: _names(waves)[-1] == "counter_tb.count", 5)


def test_a_file_beside_another_and_closed(window, project):
    waves = window._waves
    for name, value in (("one.vcd", "b0101 $"), ("two.vcd", "b0111 $")):
        (project / name).write_text(WAVES.replace("b0101 $", value))
        window._post(lambda name=name: window._see(name))
        window.app.wait_until(lambda: window.wv_open.text == f"{name} \u25be", 10)
    _pick(window, "one.vcd", waves._pick_against)
    window.app.wait_until(lambda: waves.beside is not None, 10)
    (project / "one.vcd").write_text(WAVES.replace("b0101 $", "b0111 $"))
    window.app.wait_until(lambda: waves.beside is not None and not waves.beside.starts, 20)
    assert [label for label, _act in waves._row_menu("one.vcd")] == ["Compare with one.vcd", "Close one.vcd"]
    window._post(lambda: waves._close("one.vcd"))
    window.app.wait_until(lambda: waves.beside is None, 10)
    window._post(lambda: waves._close("two.vcd"))
    window.app.wait_until(lambda: waves.waves is None and window.wv_open.text == "No waves \u25be", 10)


def test_other_waves_are_picked_from_a_list(window, project):
    waves = _run_twice(window, project)
    _pick(window, "counter_tb, the run before", waves._pick_shown)
    window.app.wait_until(lambda: waves.view.rows[1].signal.trace.values[1] == "0101", 10)
    assert waves._number == 1
    _simulated(window)
    window.app.wait_until(lambda: window.wv_open.text == "counter_tb \u25be", 10)


def test_a_file_that_is_not_waves_says_so(window, project):
    (project / "made.vcd").write_text("no waves")
    window._post(lambda: window._see("made.vcd"))
    window.app.wait_until(lambda: window.wv_note.value.startswith("made.vcd: this is no VCD file"), 10)


def test_a_file_opens_in_a_project_without_a_simulator(tmp_path):
    (tmp_path / "made.vcd").write_text(WAVES)
    (tmp_path / "a.v").write_text("module one;\n  reg count;\nendmodule\nmodule two;\n  reg count;\nendmodule\n")
    core = open_workspace(tmp_path)
    assert "count" in core.commands.run("fpga.waves", file="made.vcd")
    window = build_window(core)
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._see("made.vcd"))
            app.wait_until(lambda: window.wv_open.text == "made.vcd \u25be", 10)
            app.wait_until(lambda: "count" in _drawn(window), 10)
            window._post(lambda: window._waves._select(1))
            window._post(window._waves._keys()["C"])
            app.wait_until(lambda: window.quick_open.open, 10)
            assert window._quick._labels == ["one  a.v:2", "two  a.v:5"]
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: window.current_path == "a.v" and window._documents["a.v"].caret[0] == 4, 10)
    finally:
        window.close()


@pytest.mark.parametrize("is_project", [True, False])
def test_the_states_of_a_verilog_machine_are_shown_by_name(tmp_path, is_project):
    if is_project:
        (tmp_path / "fpga.toml").write_text('top = "sender"\nsources = ["sender.v"]\n')
    (tmp_path / "sender.v").write_text(
        "module sender(input clk);\n  localparam IDLE = 2'd0, DATA = 2'd2;\n  reg [1:0] state;\n"
        "  always @(posedge clk) case (state)\n    IDLE: state <= DATA;\n    DATA: state <= IDLE;\n  endcase\nendmodule\n"
    )
    (tmp_path / "made.vcd").write_text(
        "$timescale 1ns $end\n$scope module sender $end\n$var reg 2 ! state [1:0] $end\n$upscope $end\n$enddefinitions $end\n#0\nbxx !\n#5\nb0 !\n#9\nb10 !\n#12\n"
    )
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._see("made.vcd"))
            app.wait_until(lambda: window._waves.view.rows and window._waves.view.rows[0].names, 10)
            waves = window._waves
            assert waves.view.rows[0].written == "names" and "radix" not in waves._lines[0].said
            app.wait_until(lambda: window.wv_radix.value == "names", 5)
            assert "Show by Name" not in waves._offered() and "Show as Hexadecimal" in waves._offered()
            window._post(lambda: waves._chosen("Show as Hexadecimal"))
            app.wait_until(lambda: waves.view.rows[0].written == "hex" and waves._lines[0].said.get("radix") == "hex", 5)
            assert "Show by Name" in waves._offered()
    finally:
        window.close()
