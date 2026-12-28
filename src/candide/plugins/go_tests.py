"""The tests of a Go project: where they are written, read from the sources without running anything, and what a run of
`go test` says of each. A test's name here is its file, then go's own: `geo/geo_test.go::TestArea::small`. The
benchmarks are read there too, for the project's targets."""

from __future__ import annotations

import itertools
import pathlib
import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass

from candide.core.ansi import strip_ansi
from candide.core.workspace import names_a_project_file
from candide.plugins import go_races
from candide.plugins.build_model import MAX_OUTPUT_CHARS, TestResult
from candide.plugins.compiler_output import resolve, shown
from candide.plugins.failing_place import own_place
from candide.plugins.go_messages import TestRun

_NOT_CODE = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|`[^`]*`', re.DOTALL)
_TEST = re.compile(r"^func (?P<name>(?:Test|Fuzz)(?![a-z])\w*)\(\s*\w+\s+\*\w+\.(?:T|F)\s*\)", re.MULTILINE)
_BENCHMARK = re.compile(r"^func (?P<name>Benchmark(?![a-z])\w*)\(\s*\w+\s+\*testing\.B\s*\)", re.MULTILINE)
_EXAMPLE = re.compile(r"^func (?P<name>Example(?![a-z])\w*)\(\).*?^\}", re.MULTILINE | re.DOTALL)
_EXPECTED = re.compile(r"^\s*//\s*(?:unordered )?output:", re.MULTILINE | re.IGNORECASE)  # without it go does not run one
_PLACE = re.compile(r"^\s*(?P<file>[^\s:]+\.go):(?P<line>\d+): (?P<message>.*)$")
_OF_TESTIFY = re.compile(r"^\s*\t(?P<part>Error Trace|Error|Messages|Test):\s*\t(?P<said>.*)$")  # what it prints below the place, each part on lines of its own
_MOST_BELOW, _MOST_SAID = 40, 300  # lines, letters
_FRAME = re.compile(r"^\s+(?P<file>(?:[A-Za-z]:)?[^:]+\.go):(?P<line>\d+)(?: \+0x[0-9a-f]+)?$")  # of a panic
_SPECIAL = re.compile(r"[\\.+*?()|\[\]{}^$]")
_WORDS = {"pass": "OK", "fail": "FAIL", "skip": "SKIP", "": "ERROR"}
_ANSWER_OF = {"PASS": True, "FAIL": False, "SKIP": None}  # what a run of one test said of it
_RESULT = re.compile(r"^\s*--- (?P<result>PASS|FAIL|SKIP): (?P<name>.+?) \(\d")  # a subtest's line is indented
_TIMED_OUT = "panic: test timed out after"  # go's own limit, ten minutes
_RUNNING_ONE = re.compile(r"^\s*=== RUN\s+(?P<name>.+?)\s*$")
_FAILED_PACKAGE = "FAIL\t"  # the line of a package that failed; the run of a test that panicked has none of its own
_NOTHING_RAN = ("[build failed]", "[setup failed]")  # go says nothing of a test then


@dataclass(frozen=True)
class Written:
    id: str
    path: str
    line: int  # from 0
    package: str
    name: str  # go's: "TestArea/small"


def tests_of(package: str, path: str, text: str) -> list[Written]:
    code = _code(text)
    examples = [match for match in _EXAMPLE.finditer(code) if _EXPECTED.search(text, match.start(), match.end())]
    found = sorted([*_TEST.finditer(code), *examples], key=lambda match: match.start())
    return _written(package, path, code, found)


def benchmarks_of(package: str, path: str, text: str) -> list[Written]:
    """Those of a file of tests: `func BenchmarkJoin(b *testing.B)`, told from the rest as a test is."""
    code = _code(text)
    return _written(package, path, code, _BENCHMARK.finditer(code))


def _code(text: str) -> str:
    """The text without its comments and its strings, each character still on its line."""
    return _NOT_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), text)


def _written(package: str, path: str, code: str, found: Iterable[re.Match]) -> list[Written]:
    return [Written(id_of(path, match["name"]), path, code.count("\n", 0, match.start()), package, match["name"]) for match in found]


def id_of(path: str, name: str) -> str:
    return "::".join([path, *(part.replace("::", ":") for part in name.split("/"))])


def pattern_of(names: Iterable[str]) -> str:
    """What chooses these tests, for -run: each level of a name has its own expression."""
    return "|".join("/".join(f"^{_SPECIAL.sub(r'\\\g<0>', part)}$" for part in name.split("/")) for name in dict.fromkeys(names))


def go_name_of(id: str) -> str:
    """go's own name of a test, from the name it has here: `TestArea/one_case`."""
    return "/".join(id.split("::")[1:])


def answer_of(id: str, lines: Iterable[str]) -> bool | None:
    """What a run of `go test` for the test `id` alone said: True when it passed, False when it failed, None when it tells
    nothing. Not by the exit code alone: a package that does not build, or a test that is not there, fails or passes
    without saying anything of that test."""
    said = [strip_ansi(line) for line in lines]
    name = go_name_of(id)
    own = re.compile(rf"--- (PASS|FAIL|SKIP): {re.escape(name)} \(\d")  # after what the test printed without ending its line
    if (last := next(filter(None, map(own.search, reversed(said))), None)) is not None:  # one before may be the test's own words
        return _ANSWER_OF[last[1]]
    if any(word in line for line in said for word in (*_NOTHING_RAN, _TIMED_OUT)):
        return None
    if not any((found := _RUNNING_ONE.match(line)) is not None and found["name"] == name for line in said):
        return None
    return False if any(line.startswith(_FAILED_PACKAGE) for line in said) else None  # a panic ends it without its line


def command_of(id: str) -> str:
    """What a user would type to run it."""
    path, *names = id.split("::")
    folder = pathlib.PurePosixPath(path).parent if path.endswith(".go") else pathlib.PurePosixPath(path)
    run = f" -run {shlex.quote(pattern_of(['/'.join(names)]))}" if names else ""
    return f"go test{run} {shlex.quote(f'./{folder}' if str(folder) != '.' else '.')}"


def results_of(
    runs: Mapping[tuple[str, str], TestRun], written: Iterable[Written], folders: Mapping[str, pathlib.Path], root: pathlib.Path
) -> Iterator[tuple[TestResult, Written]]:
    """`folders`: each package's, where the paths its tests print start."""
    by_name = {(test.package, test.name): test for test in written}
    broken = {(package, name.rpartition("/")[0]) for (package, name), run in runs.items() if run.result == "fail"}
    for (package, name), run in runs.items():
        of = by_name.get((package, name.partition("/")[0]))
        if of is None or package not in folders:
            continue
        failed_at, message = _told(run, folders[package], root) if run.result in ("fail", "") else (None, "")
        if not run.result and not failed_at:
            failed_at, message = (of.path, of.line), _last_words(run.lines)
        if (package, name) in broken and not failed_at:
            continue  # one of its cases failed, not itself
        test = Written(id_of(of.path, name), of.path, of.line, package, name)
        said = "" if run.result == "pass" else "\n".join(run.lines).strip("\n")[-MAX_OUTPUT_CHARS:]
        yield TestResult(test.id, _WORDS[run.result], run.seconds, said, message, failed_at, (of.path, of.line)), test


def _told(run: TestRun, folder: pathlib.Path, root: pathlib.Path) -> tuple[tuple[str, int] | None, str]:
    """Where a failed test says it failed, and its words."""
    panic = next((line.strip() for line in run.lines if line.startswith("panic: ")), "")
    match = next(filter(None, map(_PLACE.match, [run.error, *run.lines])), None)
    if match and match["message"] == go_races.DETECTED and (races := go_races.races_of(run.lines, lambda file, line: own_place(file, line, folder, root))):
        return races[0][:2]
    if not panic and match:
        return _in_project(match, folder, root), match["message"].strip() or _said_below(run.lines, match.string)
    frames = (_in_project(match, folder, root) for match in map(_FRAME.match, run.lines) if match)
    first = next((line.strip() for line in run.lines if line.strip()), "")
    return next(filter(None, frames), None), panic or first


def _last_words(lines: list[str]) -> str:
    """Of a test in which the program ended, as with log.Fatal."""
    said = next((line.strip() for line in reversed(lines) if line.strip() and not line.startswith("=== ")), "")
    return f"the program ended in this test: {said}"[:_MOST_SAID] if said else "the program ended in this test"


def _said_below(lines: list[str], place: str) -> str:
    """Of a message that begins on the next line: testify's reason, less the whole difference it prints after it; else the first words."""
    at = next((number for number, line in enumerate(lines) if line == place), len(lines))
    below = list(itertools.takewhile(lambda line: not _PLACE.match(line), lines[at + 1 : at + 1 + _MOST_BELOW]))
    parts: dict[str, list[str]] = {}
    part = ""
    for line in below:
        if found := _OF_TESTIFY.match(line):
            part = found["part"]
        parts.setdefault(part, []).append((found["said"] if found else line).strip())
    if "Error" not in parts:
        return next((line.strip() for line in below if line.strip()), "")[:_MOST_SAID]
    reason = itertools.takewhile(lambda line: line != "Diff:", parts["Error"])
    return ": ".join(filter(None, (" ".join(filter(None, words)) for words in (reason, parts.get("Messages", [])))))[:_MOST_SAID]


def _in_project(match: re.Match, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    path = shown(resolve(match["file"], folder), root)
    return (path, max(int(match["line"]) - 1, 0)) if names_a_project_file(path) and (root / path).is_file() else None


def read_tests(packages: Iterable, root: pathlib.Path, read: Callable[[pathlib.Path], str | None]) -> tuple[list[Written], list[Written]]:
    """The tests of the packages, and their benchmarks."""
    files = [(package.name, shown(package.folder / file, root), read(package.folder / file) or "") for package in packages for file in package.test_files]
    return [test for file in files for test in tests_of(*file)], [benchmark for file in files for benchmark in benchmarks_of(*file)]
