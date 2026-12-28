"""Test benches in Python with cocotb (https://www.cocotb.org): a file with tests drives one module of the design, in Verilog or
VHDL. No Makefile is needed: which module is found, and candide_cocotb runs the simulator."""

from __future__ import annotations

import ast
import json
import pathlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core import fpga_tools
from candide.core.files import read_regular
from candide.plugins.build_model import TestResult

PROGRAM = "cocotb"  # the Python that has it
STOP = "10 ms"  # of simulated time, when the project says none: a test that waits for ever would fill the disk
HELPER = pathlib.Path(__file__).parent.parent / "hdl_helper" / "candide_cocotb.py"
NO_TEST_RAN = "cocotb knows no test of this name"
_LARGEST = 1 << 20
_RESULT = "candide-cocotb: "
_TESTS = re.compile(r"^@cocotb\.(?:test|parametrize)\b|^@test(?=[ \t]*(?:\(|$))", re.MULTILINE)
_IMPORTS = re.compile(r"^\s*(?:from|import)\s+cocotb\b", re.MULTILINE)
_TOP = re.compile(r"^\s*(?:export\s+)?(?:COCOTB_)?TOPLEVEL\s*[:?]?=\s*(\w+)", re.MULTILINE)
_OF_TEST = re.compile(r"^(?:test|tb|cocotb)_|_(?:test|tb|cocotb)$", re.IGNORECASE)
_FRAME = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)')
_BEGINS = re.compile(r"\b(?:running|skipping) (?P<name>\S.*) \(\d+/\d+\)$")
_FIELDS = {"name": str, "line": int, "ok": bool, "skipped": bool, "said": str, "until": int | float, "seconds": int | float}
_LONGEST = 1e15  # ns, which leaves out "infinity" and "not a number" too
_NO_REASON = "Test failed with RANDOM_SEED="  # what cocotb 1 notes of any test that failed
_WHY = re.compile(r"^\s*(?P<why>\w*(?:Error|Exception|Interrupt)\b(?::.*)?)$")


@dataclass(frozen=True)
class Written:
    """A test as the source of a file in Python declares it."""

    name: str
    line: int  # of its `def`, from 0
    several: bool = False  # one of a parametrize: only a run says the name of each of its cases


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


def written_in(text: str) -> list[Written]:
    """The tests written at the top of the file, with the line of their `def`; none when the text does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    by_name = _imports(tree, "test")
    functions = (node for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef))
    return [written for node in functions if (written := _declared(node, by_name)) is not None]


def _declared(node, by_name: bool) -> Written | None:
    """One that a decorator makes a test of cocotb's, alone or in several cases."""
    test = next((decorator for decorator in node.decorator_list if _is_test(decorator, by_name)), None)
    several = any(_head_of(decorator) == ("cocotb", "parametrize") for decorator in node.decorator_list)
    if test is None and not several:
        return None
    return Written(_named(test) or node.name, node.lineno - 1, several)


def _is_test(decorator, by_name: bool) -> bool:
    """`by_name`: the file imports `test` itself."""
    head = _head_of(decorator)
    return head == ("cocotb", "test") or (by_name and head == ("test",))


def _head_of(decorator) -> tuple[str, ...]:
    """The name a decorator is, without what it is given: `@cocotb.test()` is ("cocotb", "test")."""
    return _dotted(decorator.func if isinstance(decorator, ast.Call) else decorator)


def _dotted(node) -> tuple[str, ...]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return (node.id, *reversed(parts)) if isinstance(node, ast.Name) else ()


def _named(decorator) -> str:
    """The name a decorator gives its test, when it gives a plain string."""
    given = None if not isinstance(decorator, ast.Call) else next((word for word in decorator.keywords if word.arg == "name"), None)
    value = None if given is None else given.value
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else ""


def _imports(tree, name: str) -> bool:
    """Whether the file has `from cocotb import <name>`."""
    return any(
        isinstance(node, ast.ImportFrom) and node.module == "cocotb" and any(alias.name == name for alias in node.names)
        for node in ast.walk(tree)
    )


def driven(path: str, modules: Iterable[str], top: str, read: Callable[[str], str | None]) -> str:
    """The module a file tests: what the Makefile beside it says, else the one it is named after, else the top one."""
    modules = {name.lower(): name for name in modules}
    said = _TOP.search(read(pathlib.PurePosixPath(path).with_name("Makefile").as_posix()) or "")
    name = pathlib.PurePath(path).stem
    asked = [said[1] if said else "", name, _OF_TEST.sub("", name), top]
    return next((modules[each.lower()] for each in asked if each.lower() in modules), "")


def step(
    python: str, simulator: str, top: str, test: str, folder: str, waves: str, stop: str, folders: Iterable[str], files: Iterable[str], only: str = ""
) -> tuple[str, ...]:
    paths = (part for each in folders for part in ("--path", each))
    chosen = ("--only", only) if only else ()
    return (
        python, "-u", str(HELPER), "--simulator", simulator, "--top", top, "--test", test, "--folder", folder, "--waves", waves, "--stop", stop,
        *paths, *chosen, "--", *files,
    )


def test_of(name: str) -> str:
    """The test a case is one of: `test_counter::table/width=1` is one of `test_counter::table`."""
    bench, colons, test = name.partition("::")
    return f"{bench}{colons}{test.partition('/')[0]}"


def only_of(path: str, asked: Iterable[str], tests: Iterable[Written]) -> str:
    """The regular expression that chooses the tests `asked` of the file, as cocotb searches it; "" for all of them."""
    several = {test.name for test in tests if test.several}
    names = [name.partition("::")[2] for name in asked]
    chosen = [f"{re.escape(name)}/.*" if name in several else re.escape(name) for name in names]
    return f"^{re.escape(pathlib.PurePath(path).stem)}\\.(?:{'|'.join(chosen)})$" if chosen else ""


def results_of(bench: str, path: str, asked: Iterable[str], lines: Iterable[str]) -> list[TestResult]:
    """What each test of the bench came to, from the lines of its run; none when it ended before any. cocotb says that the tests which
    are not `asked` were skipped: they are left out. One asked for that it does not know has failed."""
    lines, asked = list(lines), list(asked)
    said = _results_in(lines)
    if not said:
        return []
    named = [(f"{bench}::{result['name']}", result, line) for result, line in _with_their_lines(lines, said, path)]
    found = [_result_of(name, result, line, path) for name, result, line in named if not asked or name in asked or test_of(name) in asked]
    known = {name for result in found for name in (result.name, test_of(result.name))}
    return [*found, *(TestResult(name, "FAIL", 0.0, "", NO_TEST_RAN) for name in asked if name not in known)]


def _result_of(name: str, result: dict, line: int | None, path: str) -> TestResult:
    failed = None if result["ok"] else (path, max((line or result["line"]) - 1, 0))
    return TestResult(
        name, "SKIP" if result["skipped"] else "OK" if result["ok"] else "FAIL", result["seconds"], "",
        message=result["said"] if result["ok"] else result["said"] or "failed", failed_at=failed,
        written_at=(path, max(result["line"] - 1, 0)),
    )


def messages(lines: Iterable[str], test: str) -> list[str]:
    """What failed, said as a simulator does: at the test's line that failed, and when. Without a test that ran, why."""
    lines = list(lines)
    results = _results_in(lines)
    if not results:
        name = pathlib.PurePath(test).name
        at = next((at for at, line in enumerate(lines) if _WHY.match(line)), None)  # the first: cocotb stumbles on its own afterwards
        line = _line_in(name, lines[:at]) if at is not None else None
        return [f"{test}:{line}:1:error: {lines[at].strip()}"] if line else []
    return [
        f"{test}:{line or result['line']}:1:@{round(result['until'] * 1000)}ps:(assertion error): {result['name']}: {result['said'] or 'failed'}"
        for result, line in _with_their_lines(lines, results, test) if not result["ok"]
    ]


def _results_in(lines: Iterable[str]) -> list[dict]:
    """What the helper printed of each test: what it came to, and what it said. A test may print anything too: a line that is not
    one of the helper's is none."""
    return [said for line in lines if line.startswith(_RESULT) and (said := _read(line.removeprefix(_RESULT))) is not None]


def _read(text: str) -> dict | None:
    try:
        said = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(said, dict) or not all(isinstance(said.get(name), kind) for name, kind in _FIELDS.items()):
        return None
    return said if all(0 <= said[name] < _LONGEST for name in ("line", "until", "seconds")) else None


def _with_their_lines(lines: list[str], results: list[dict], path: str) -> list[tuple[dict, int | None]]:
    """Each result with the deepest line of the file that failed in what the run said of it, and why when cocotb did not note it."""
    file = pathlib.PurePath(path)
    said_of = _by_test(lines, file.stem)
    return [(_with_its_reason(result, said_of.get(result["name"], [])), _line_in(file.name, said_of.get(result["name"], []))) for result in results]


def _by_test(lines: list[str], module: str) -> dict[str, list[str]]:
    """What the run said from the beginning of each test to that of the next one."""
    said_of: dict[str, list[str]] = {}
    said: list[str] = []
    for line in lines:
        if (begins := _BEGINS.search(line)) is not None:
            said = said_of[begins["name"].removeprefix(f"{module}.")] = []
        said.append(line)
    return said_of


def _with_its_reason(result: dict, said: list[str]) -> dict:
    if not result["said"].startswith(_NO_REASON):
        return result
    why = next((match["why"] for line in reversed(said) if (match := _WHY.match(line))), result["said"])
    return result | {"said": why.removeprefix("AssertionError: ")}


def _line_in(name: str, lines: list[str]) -> int | None:
    """The deepest line of the file `name` in the last error."""
    return next((int(match["line"]) for line in reversed(lines) if (match := _FRAME.search(line)) and pathlib.PurePath(match["file"]).name == name), None)
