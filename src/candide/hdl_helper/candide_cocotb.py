"""Runs the tests of a file written with cocotb, with the Python that has it: the project's, or the one of the FPGA tools.
Works from Python 3.8, with nothing else. Prints what each test came to on a line of its own."""

import argparse
import json
import os
import pathlib
import sys
import xml.etree.ElementTree as xml

RESULT = "candide-cocotb: "


def _runner(simulator):
    try:
        from cocotb_tools.runner import get_runner
    except ImportError:  # before cocotb 2
        from cocotb.runner import get_runner
    return get_runner(simulator)


def _keep_the_waves(runner):
    """Without waves of its own, in a format few programs read, the runner tells Icarus Verilog to write none at all."""
    command = runner._test_command
    runner._test_command = lambda: [[part for part in line if part != "-none"] for line in command()]


def _results(file):
    """`until`: the time in the simulation when the test ended; they run one after the other."""
    until = 0.0
    for case in xml.parse(str(file)).getroot().iter("testcase"):
        until += float(case.get("sim_time_ns") or 0)
        failure = next((case.find(kind) for kind in ("failure", "error") if case.find(kind) is not None), None)
        said = "" if failure is None else failure.get("error_msg") or failure.get("message") or failure.text or ""
        yield {
            "name": case.get("name"), "line": int(case.get("lineno") or 1), "ok": failure is None,
            "skipped": case.find("skipped") is not None, "said": said.strip().split("\n")[0], "until": until,
        }


def main():
    parser = argparse.ArgumentParser()
    for name in ("simulator", "top", "test", "folder", "waves", "stop"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("files", nargs="+")
    asked = parser.parse_args()
    whole = lambda path: str(pathlib.Path(path).resolve())  # noqa: E731
    test = pathlib.Path(asked.test)
    results, folder = pathlib.Path(whole(asked.folder)) / "results.xml", whole(asked.folder)
    if results.exists():
        results.unlink()
    os.environ["COCOTB_ANSI_OUTPUT"] = os.environ["COCOTB_REDUCED_LOG_FMT"] = "0"
    sys.path[:0] = [whole(test.parent), *map(whole, asked.path)]  # the runner gives it to the simulator's Python
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    files = [whole(path) for path in asked.files]
    runner = _runner(asked.simulator)
    if asked.simulator == "ghdl":
        how = ["--std=08", "-fsynopsys", "-frelaxed", "-P" + folder]  # hdl_project.VHDL_RULES
        build, extra = {"build_args": how}, ["--vcd=" + whole(asked.waves), "--stop-time=" + asked.stop.replace(" ", "")]
        run = {"test_args": how, "plusargs": extra}
    else:
        folders = list(dict.fromkeys(str(pathlib.Path(path).parent) for path in files))
        build, run = {"build_args": ["-s", "candide_waves"], "timescale": ("1ns", "1ps"), "includes": folders}, {}
    _keep_the_waves(runner)
    runner.build(sources=files, hdl_toplevel=asked.top, build_dir=folder, always=True, **build)
    try:
        runner.test(hdl_toplevel=asked.top, test_module=test.stem, build_dir=folder, test_dir=folder, results_xml=str(results), **run)
    except SystemExit:  # some versions, when a test failed
        pass
    if not results.exists():
        sys.exit("no test ran")
    found = list(_results(results))
    for result in found:
        print(RESULT + json.dumps(result), flush=True)
    sys.exit(0 if found and all(result["ok"] for result in found) else 1)


if __name__ == "__main__":
    main()
