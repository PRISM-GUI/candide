"""Test benches in Python with cocotb (https://www.cocotb.org): a file with tests drives one module of the design, in Verilog or
VHDL. No Makefile is needed: which module is found, and candide_cocotb runs the simulator."""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Callable, Iterable

from candide.core import fpga_tools
from candide.core.files import read_regular

PROGRAM = "cocotb"  # the Python that has it
STOP = "10 ms"  # of simulated time, when the project says none: a test that waits for ever would fill the disk
HELPER = pathlib.Path(__file__).parent.parent / "hdl_helper" / "candide_cocotb.py"
_LARGEST = 1 << 20
_RESULT = "candide-cocotb: "
_TESTS = re.compile(r"^@cocotb\.(?:test|parametrize)\b|^@test\s*\(", re.MULTILINE)
_IMPORTS = re.compile(r"^\s*(?:from|import)\s+cocotb\b", re.MULTILINE)
_TOP = re.compile(r"^\s*(?:export\s+)?(?:COCOTB_)?TOPLEVEL\s*[:?]?=\s*(\w+)", re.MULTILINE)
_OF_TEST = re.compile(r"^(?:test|tb|cocotb)_|_(?:test|tb|cocotb)$", re.IGNORECASE)
_FRAME = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)')
_WHY = re.compile(r"^\s*(?P<why>\w*(?:Error|Exception|Interrupt)\b(?::.*)?)$")


def are_tests(root: pathlib.Path, files: Iterable[str]) -> list[str]:
    """Those of `files` that only a simulator can run: pytest would find nothing to give their tests."""
    found = []
    for path in files:
        if path.endswith(".py"):
            try:
                text = read_regular(root / path, _LARGEST, allow_symlink=False).decode("utf-8", errors="replace")
            except OSError:
                continue
            found += [path] if first_test(text) is not None else []
    return found


def python_of_the_tools(root: pathlib.Path) -> str | None:
    return fpga_tools.program("tabbypy3", root)


def packages_of_the_tools(root: pathlib.Path) -> list[str]:
    """Where the cocotb of the FPGA tools is, for an editor to know its names."""
    python = python_of_the_tools(root)
    if python is None:
        return []
    folders = (pathlib.Path(python).resolve().parent.parent / "lib").glob("python3*/site-packages/cocotb-*.egg")
    return [str(folder) for folder in folders if folder.is_dir()]


def first_test(text: str) -> int | None:
    """Where the first test of a file is; None when it has none."""
    match = _TESTS.search(text) if _IMPORTS.search(text) else None
    return match.start() if match else None


def driven(path: str, modules: Iterable[str], top: str, read: Callable[[str], str | None]) -> str:
    """The module a file tests: what the Makefile beside it says, else the one it is named after, else the top one."""
    modules = {name.lower(): name for name in modules}
    said = _TOP.search(read(pathlib.PurePosixPath(path).with_name("Makefile").as_posix()) or "")
    name = pathlib.PurePath(path).stem
    asked = [said[1] if said else "", name, _OF_TEST.sub("", name), top]
    return next((modules[each.lower()] for each in asked if each.lower() in modules), "")


def step(python: str, simulator: str, top: str, test: str, folder: str, waves: str, stop: str, folders: Iterable[str], files: Iterable[str]) -> tuple[str, ...]:
    paths = (part for each in folders for part in ("--path", each))
    return (
        python, "-u", str(HELPER), "--simulator", simulator, "--top", top, "--test", test, "--folder", folder, "--waves", waves, "--stop", stop,
        *paths, "--", *files,
    )


def messages(lines: Iterable[str], test: str) -> list[str]:
    """What failed, said as a simulator does: at the test's line that failed, and when. Without a test that ran, why."""
    lines = list(lines)
    results = [json.loads(line.removeprefix(_RESULT)) for line in lines if line.startswith(_RESULT)]
    if not results:
        at = next((at for at, line in enumerate(lines) if _WHY.match(line)), None)  # the first: cocotb stumbles on its own afterwards
        line = _line_in(test, lines[:at]) if at is not None else None
        return [f"{test}:{line}:1:error: {lines[at].strip()}"] if line else []
    found, begins = [], 0
    for result in results:
        ends = next((at for at in range(begins, len(lines)) if re.search(rf"\b{re.escape(result['name'])} (?:failed|passed|errored)", lines[at])), len(lines))
        if not result["ok"]:
            line = _line_in(test, lines[begins:ends]) or result["line"]
            found.append(f"{test}:{line}:1:@{round(result['until'] * 1000)}ps:(assertion error): {result['name']}: {result['said'] or 'failed'}")
        begins = ends
    return found


def _line_in(test: str, lines: list[str]) -> int | None:
    """The deepest line of the test's file in the last error."""
    name = pathlib.PurePath(test).name
    return next((int(match["line"]) for line in reversed(lines) if (match := _FRAME.search(line)) and pathlib.PurePath(match["file"]).name == name), None)
