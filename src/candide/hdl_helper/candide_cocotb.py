"""Runs the tests of a file written with cocotb, with the Python that has it: the project's, or the one of the FPGA tools.
Works from Python 3.8, with nothing else. Prints what each test came to on a line of its own."""

import argparse
import json
import os
import pathlib
import re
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


def _only(pattern):
    """The tests the simulator's Python runs: cocotb 2 searches `COCOTB_TEST_FILTER`, the first version takes names in `TESTCASE`."""
    os.environ["COCOTB_TEST_FILTER"] = pattern
    names = _named(pattern)
    if names and _is_the_first_version():
        os.environ["TESTCASE"] = names


def _named(pattern):
    """The names `pattern` lists, and nothing else beside them: cocotb 1 knows no filter, only names."""
    found = re.fullmatch(r"\^[^()]*\\\.\(\?:([^()]*)\)\$", pattern)
    parts = [] if found is None else found[1].split("|")
    return ",".join(parts) if parts and all(re.fullmatch(r"\w+", part) for part in parts) else ""


def _is_the_first_version():
    """cocotb 2 refuses `TESTCASE` beside its filter; before it, that variable was how a whole module's tests were chosen."""
    try:
        import cocotb
    except Exception:  # not there, or it will not be imported outside a simulation
        return False
    return str(getattr(cocotb, "__version__", "")).startswith("1.")


def _results(file, test):
    """Of the tests of the file `test`. `until`: the time in the simulation when the test ended; they run one after the other. `seconds`: its real time."""
    until = 0.0
    for case in xml.parse(str(file)).getroot().iter("testcase"):
        until += float(case.get("sim_time_ns") or 0)
        failure = next((case.find(kind) for kind in ("failure", "error") if case.find(kind) is not None), None)
        said = "" if failure is None else failure.get("error_msg") or failure.get("message") or failure.text or ""
        here = pathlib.PurePath(case.get("file") or test.name).name == test.name  # a factory's are in cocotb's own file
        yield {
            "name": case.get("name"), "line": int(case.get("lineno") or 1) if here else 1, "ok": failure is None,
            "skipped": case.find("skipped") is not None, "said": said.strip().split("\n")[0], "until": until,
            "seconds": float(case.get("time") or 0),
        }


def main():
    parser = argparse.ArgumentParser()
    for name in ("simulator", "top", "test", "folder", "waves", "stop"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--only", default="")  # the tests to run: a regular expression, or none for all of them
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("files", nargs="+")
    asked = parser.parse_args()
    whole = lambda path: str(pathlib.Path(path).resolve())  # noqa: E731
    test = pathlib.Path(asked.test)
    results, folder = pathlib.Path(whole(asked.folder)) / "results.xml", whole(asked.folder)
    if results.exists():
        results.unlink()
    os.environ["COCOTB_ANSI_OUTPUT"] = os.environ["COCOTB_REDUCED_LOG_FMT"] = "0"
    if asked.only:
        _only(asked.only)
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
    found = list(_results(results, test))
    for result in found:
        print(RESULT + json.dumps(result), flush=True)
    sys.exit(0 if found and all(result["ok"] for result in found) else 1)


if __name__ == "__main__":
    main()
