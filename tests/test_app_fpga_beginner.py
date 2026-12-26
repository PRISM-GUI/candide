"""The window on a folder with one file in Verilog and nothing else: what a beginner has."""

import prism

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust

BLINKY = "module blinky (\n  input clk,\n  output led\n);\nendmodule\n"


def test_the_first_test_bench_is_offered_and_written(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")  # no simulator is needed to be told
    (tmp_path / "blinky.v").write_text(BLINKY)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            app.wait_until(lambda: window._menu_bar.needs()["simulates"], 10)
            window._post(lambda: window._open("blinky.v"))
            app.wait_until(lambda: window.current_path == "blinky.v", 10)
            window._post(lambda: window._run_chosen("Simulate"))
            app.wait_until(lambda: "no test bench to simulate yet" in window.of_text.value, 10)
            window._post(window._offers._accept)
            app.wait_until(lambda: window.current_path == "blinky_tb.v", 10)
            assert ".clk(clk), .led(led)" in (tmp_path / "blinky_tb.v").read_text()
            app.wait_until(lambda: "test bench" not in window.of_text.value or not window.of_there.value, 10)
    finally:
        window.close()


def test_simulate_in_a_folder_that_nothing_builds_says_so(tmp_path):
    (tmp_path / "a.txt").write_text("")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(window._waves.simulate)
            app.wait_until(lambda: "Nothing to simulate" in window.status.value, 10)
    finally:
        window.close()
