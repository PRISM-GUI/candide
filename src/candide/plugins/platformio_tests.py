"""The tests of a PlatformIO project: where they are written, read from the sources without running anything, and what a
run of `pio test` says of each, from the JSON report it writes. A test's name here is its file, then Unity's own:
`test/test_sum/test_main.cpp::test_two_and_two`. A suite is a folder `test/test_*` with sources, named by its path
below `test`: `test_sum`, `test_desktop/test_deep`."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from candide.core.workspace import names_a_project_file
from candide.plugins.build_model import MAX_OUTPUT_CHARS, TestResult
from candide.plugins.compiler_output import shown

_NOT_CODE = re.compile(r'R"([A-Za-z0-9_]*)\(.*?\)\1"|//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.DOTALL)
_RUN_TEST = re.compile(r"\bRUN_TEST\s*\(\s*(?P<name>\w+)\s*(?:,[^)]*)?\)")
_WORDS = {"PASSED": "OK", "FAILED": "FAIL", "SKIPPED": "SKIP", "ERRORED": "ERROR"}  # the statuses pio 6.2.0 writes


@dataclass(frozen=True)
class Written:
    """A test as its source declares it."""

    id: str
    path: str
    line: int  # from 0
    name: str  # Unity's own
    suite: str


def suite_of(path: str) -> str:
    """The suite a source belongs to: the folders named test_* above it, below `test`; "" when it is in none."""
    parts = pathlib.PurePosixPath(path).parts
    below = parts[1:-1] if parts[:1] == ("test",) else ()
    taken = []
    for part in below:
        if not part.startswith("test_"):
            break
        taken.append(part)
    return "/".join(taken)


def written_in(path: str, text: str) -> list[Written]:
    """The RUN_TEST(name) of one source, each at the line of its function when the file has one, else of the RUN_TEST."""
    code = _NOT_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), text)
    found = []
    for match in _RUN_TEST.finditer(code):
        name = match["name"]
        definition = re.search(rf"^[ \t]*(?:static[ \t]+)?void[ \t]+{re.escape(name)}[ \t]*\([^;]*?\)\s*\{{", code, re.MULTILINE)
        at = definition.start() if definition is not None else match.start()
        found.append(Written(f"{path}::{name}", path, code.count("\n", 0, at), name, suite_of(path)))
    return found


def results_of(report: object, environment: str, written: Iterable[Written], root: pathlib.Path) -> list[TestResult]:
    """What a run says, from the report pio wrote; [] for a report of another shape. `environment`: the one that ran;
    the suites of the others are left out. `root`: the project's folder, to know whether a place is in it."""
    if not isinstance(report, dict) or not isinstance(report.get("test_suites"), list):
        return []
    by_name = {(test.suite, test.name): test for test in written}
    found = []
    for suite in report["test_suites"]:
        if not isinstance(suite, dict) or suite.get("env_name") != environment:
            continue
        name, cases = suite.get("test_name"), suite.get("test_cases")
        if not isinstance(name, str) or not isinstance(cases, list):
            continue
        failed = any(isinstance(case, dict) and case.get("status") == "FAILED" for case in cases)
        for case in cases:
            if not isinstance(case, dict):
                continue
            case_name, status = case.get("name"), case.get("status")
            if not isinstance(case_name, str) or not isinstance(status, str) or status not in _WORDS:
                continue
            word = _WORDS[status]
            if case_name == f"{environment}:{name}":
                # the program itself, which pio adds when it returns the number of failed tests: left out when a case
                # of its suite FAILED, kept otherwise (it crashed, or did not compile), as the suite itself
                if not failed:
                    found.append(TestResult(name, word, _seconds(case, suite), _output(case, word), _message(case)))
                continue
            of = by_name.get((name, case_name))
            path, place = _source(case, root)
            if of is not None:
                id, written_at = of.id, (of.path, of.line)
            else:
                id, written_at = (f"{path}::{case_name}", place) if path else (case_name, None)
            failed_at = place if word in ("FAIL", "ERROR") else None
            found.append(TestResult(id, word, _seconds(case, suite), _output(case, word), _message(case), failed_at, written_at))
    return _each_once(found)


def _each_once(found: list[TestResult]) -> list[TestResult]:
    """A folder of tests is built with those of the folders in it, which are run on their own too: of a test's results, one
    that says it failed is kept, else the last."""
    kept: dict[str, TestResult] = {}
    for each in found:
        if each.name not in kept or kept[each.name].result not in ("FAIL", "ERROR"):
            kept[each.name] = each
    return list(kept.values())


def _source(case: dict, root: pathlib.Path) -> tuple[str, tuple[str, int] | None]:
    """The file a case names, as shown, and its place (line from 0) when it is a file of the project that is there."""
    source = case.get("source")
    file = source.get("file") if isinstance(source, dict) else None
    if not isinstance(file, str) or not file:
        return "", None
    path = shown(pathlib.PurePath(file), root)
    line = source.get("line")
    if not isinstance(line, int) or isinstance(line, bool) or not names_a_project_file(path) or not (root / path).is_file():
        return path, None
    return path, (path, max(line - 1, 0))


def _seconds(case: dict, suite: dict) -> float:
    for holder in (case, suite):
        value = holder.get("duration")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return 0.0


def _message(case: dict) -> str:
    said = case.get("message") or case.get("exception")
    return said if isinstance(said, str) else ""


def _output(case: dict, word: str) -> str:
    said = case.get("stdout")
    return "" if word == "OK" or not isinstance(said, str) else said[-MAX_OUTPUT_CHARS:]
