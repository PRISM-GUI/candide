"""The tests of a JavaScript or TypeScript project: where they are written, read from the sources without running anything,
and what a run of vitest, jest, mocha or `node --test` says of each. A test's name here is its file, then its groups:
`src/sum.test.ts::sum::adds`."""

from __future__ import annotations

import json
import pathlib
import re
import shlex
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from fnmatch import fnmatch

from candide.core.ansi import strip_ansi
from candide.plugins.build_model import MAX_OUTPUT_CHARS, TestResult
from candide.plugins.compiler_output import shown
from candide.plugins.node_project import FILE, alternatives


def of_script_in(file: str) -> str:
    """The one row of a package whose tests Candide does not know how to read; `file`: its package.json."""
    return f"{file}::test"


_NAMED_SO = re.compile(r"(?:^|/)[^/]*\.(?:test|spec)\.[cm]?[jt]sx?$")
_IN_TESTS = re.compile(r"(?:^|/)__tests__/.*\.[cm]?[jt]sx?$")
_NODES = re.compile(r"(?:^|/)(?:(?:[^/]*[.\-_])?test|test-[^/]*)\.[cm]?[jt]s$|(?:^|/)test/.*\.[cm]?[jt]s$")
_UNDER_TEST = re.compile(r"(?:^|/)test/.*\.[cm]?[jt]s$")
_VITEST_SINCE = {"--includeTaskLocation": (3, 0), "--hookTimeout": (2, 0), "--no-file-parallelism": (1, 1)}  # each tried with the versions around
_MOST_LETTERS = 1_000_000  # of one file: a larger one was made by a program


@dataclass(frozen=True)
class Framework:
    name: str  # the program a script starts
    package: str  # in node_modules; "" for node's own
    files: tuple[re.Pattern[str], ...]
    with_value: frozenset[str]  # its options whose value is the next word
    by_words: bool = False  # whether only the files a script names, not the pattern of their names, tell which are its tests

    def options_in(self, words: list[str]) -> list[str]:
        """What a script asks of it, without the files."""
        kept, taken = [], False
        for word in words[1:]:
            if taken or word.startswith("-"):
                kept.append(word)
            taken = not taken and word in self.with_value
        return kept

    def files_in(self, words: list[str]) -> list[str]:
        options = self.options_in(words)
        return [word.removeprefix("./") for word in words[1:] if word not in options]

    def is_test_file(self, path: str, words: list[str]) -> bool:
        asked = self.files_in(words) if self.by_words else []
        return any(_matches(path, one) for one in asked) if asked else any(kind.search(path) for kind in self.files)


def _matches(path: str, asked: str) -> bool:
    """`asked`: a file, with its ending or not, a glob, or a folder of them."""
    named = path.startswith(f"{asked.rstrip('/')}/") or path.rpartition(".")[0] == asked
    return named or any(fnmatch(path, one) or fnmatch(path, one.replace("**/", "")) for one in alternatives(asked))


VITEST = Framework("vitest", "vitest", (_NAMED_SO,), frozenset({"-c", "--config", "-r", "--root", "--dir", "--project", "--environment", "--pool", "--reporter", "--exclude", "--testTimeout", "--maxWorkers"}))
_JESTS = {"-c", "--config", "--rootDir", "--env", "--preset", "--selectProjects", "-w", "--maxWorkers", "--testMatch", "--testRegex", "--testEnvironment"}
_JESTS |= {"--testPathPattern", "--testPathPatterns", "--testPathIgnorePatterns", "--testTimeout", "--setupFilesAfterEnv", "--coverageProvider", "--cacheDirectory"}
JEST = Framework("jest", "jest", (_NAMED_SO, _IN_TESTS), frozenset(_JESTS))
REACT = replace(JEST, name="react-scripts", package="react-scripts")  # jest behind `react-scripts test`, which takes its options
NODE = Framework("node", "", (_NODES,), frozenset({"--import", "-r", "--require", "--loader", "--experimental-loader", "-C", "--conditions"}), by_words=True)
_MOCHAS = frozenset({
    "-r", "--require", "-R", "--reporter", "-O", "--reporter-option", "--reporter-options", "-t", "--timeout", "--timeouts", "-u", "--ui",
    "--config", "--package", "--extension", "--file", "--ignore", "--exclude", "-n", "--node-option", "-j", "--jobs", "--retries", "--slow",
    "-s", "-g", "--grep", "-f", "--fgrep", "--global", "--globals", "--watch-files", "--watch-ignore",
})
MOCHA = Framework("mocha", "mocha", (_NAMED_SO, _UNDER_TEST), _MOCHAS, by_words=True)


def as_node(words: list[str]) -> list[str]:
    """`tsx --test` is node, reading TypeScript: https://tsx.is/node-enhancement"""
    if words and pathlib.PurePosixPath(words[0]).name == "tsx" and "--test" in words and "watch" not in words:
        return ["node", "--import", "tsx", *words[1:]]
    return words


def framework_of(words: list[str]) -> Framework | None:
    """Which one a script's command starts."""
    program = pathlib.PurePosixPath(words[0]).name if words else ""
    if program == "node":
        return NODE if "--test" in words else None
    if program == "react-scripts":
        return REACT if "test" in words else None
    return {"vitest": VITEST, "jest": JEST, "mocha": MOCHA}.get(program)


# Written

_NOT_CODE = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`"""
    r"""|(?<=[(,=:\[!&|?{};])(?P<space>\s*)/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/""",
    re.DOTALL,
)
_CALL = re.compile(r"(?<![\w.$])(?P<what>describe|suite|context|it|test|specify)(?P<more>(?:\s*\.\s*\w+)*)\s*(?=\()")
_TITLE = re.compile(r"""\s*(?P<quote>["'`])(?P<title>(?:\\.|(?!(?P=quote)).)*)(?P=quote)""", re.DOTALL)
_GROUPS = {"describe", "suite", "context"}
_ASKS_FIRST = {"each", "for", "skipIf", "runIf"}  # their own parentheses, or a table, come before the test's
_FILLED = re.compile(r"%[sdifjoOcp#$%]|\$\{[^}]*\}|\$[\w.#]+")  # what a row of a table fills in a title
_BETWEEN = "(?: >)? "  # a group's name and the next: a space for jest, " > " for vitest since its version 5
_ESCAPED = re.compile(r"[.*+?^${}()|\[\]\\/]")


@dataclass(frozen=True)
class Written:
    """A test as its source declares it."""

    id: str
    path: str
    line: int  # from 0
    names: tuple[str, ...]  # its groups' and its own
    several: bool = False  # one of a table, or in a group of one: its results have other names


def tests_of(path: str, text: str) -> list[Written]:
    if len(text) > _MOST_LETTERS:
        return []
    code = _NOT_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), text)
    closings = _closings(code)
    groups: list[tuple[str, int, bool]] = []  # (title, where it ends, whether of a table) of those open here
    found = []
    for call in _CALL.finditer(code):
        groups = [group for group in groups if group[1] > call.start()]
        chain = set(re.findall(r"\w+", call["more"]))
        by_table = "`" in text[call.end("more"):call.end()]  # test.each`...`(
        opens = _after(code, closings, call.end()) if chain & _ASKS_FIRST and not by_table else call.end()
        title = _TITLE.match(text, opens + 1) if opens is not None else None
        if title is None:
            continue
        name, several = _unescaped(title["title"]), bool(chain & {"each", "for"}) or (title["quote"] == "`" and "${" in title["title"])
        if call["what"] in _GROUPS:
            groups.append((name, closings.get(opens, len(code)), several))
        else:
            names = (*(group[0] for group in groups), name)
            found.append(Written(id_of(path, names), path, code.count("\n", 0, call.start()), names, several or any(group[2] for group in groups)))
    return found


def _after(code: str, closings: dict[int, int], at: int) -> int | None:
    """The parenthesis of the test itself, behind those that open at `at`."""
    behind = re.compile(r"\s*\(").match(code, closings.get(at, len(code)))
    return behind.end() - 1 if behind else None


def _closings(code: str) -> dict[int, int]:
    """Where each parenthesis opens -> just behind the one that closes it."""
    waiting, closed = [], {}
    for found in re.finditer(r"[()]", code):
        if found[0] == "(":
            waiting.append(found.start())
        elif waiting:
            closed[waiting.pop()] = found.end()
    return closed


def _unescaped(title: str) -> str:
    return re.sub(r"\\(.)", r"\1", title)


def id_of(path: str, names: Iterable[str]) -> str:
    return "::".join([path, *(" ".join(name.replace("::", ":").split()) for name in names)])


# Chosen

def pattern_of(tests: Iterable[Written], *, own_names: bool = False) -> str:
    """The regular expression that chooses these tests by name. `own_names`: without their groups', for `node --test`."""
    said = dict.fromkeys(_BETWEEN.join(_pattern(name, test.several) for name in (test.names[-1:] if own_names else test.names)) for test in tests)
    return f"^(?:{'|'.join(said)})$"


def _pattern(name: str, several: bool) -> str:
    parts = _FILLED.split(name) if several else [name]
    return ".*".join(_ESCAPED.sub(r"\\\g<0>", part) for part in parts)


def command_of(id: str) -> str:
    """What a user would type to run it."""
    path = id.partition("::")[0]
    return "npm test" if path == FILE else f"npm test -- {shlex.quote(path)}"


# Run

@dataclass(frozen=True)
class Ran:
    path: str
    names: tuple[str, ...]  # none: the file itself, which did not load
    result: str
    seconds: float = 0.0
    said: str = ""
    line: int | None = None  # from 0


_RESULTS = {"passed": "OK", "failed": "FAIL"}  # the others were not run


def of_report(text: str, root: pathlib.Path) -> list[Ran]:
    """What vitest, jest and mocha leave with their JSON reporter."""
    found = []
    for file in json.loads(text)["testResults"]:
        path, tests = shown(pathlib.PurePath(file["name"]), root), file["assertionResults"]
        if file.get("status") == "failed" and not any(test["status"] == "failed" for test in tests):  # it, or what it does before its tests
            found.append(Ran(path, (), "ERROR", said=_said(file.get("message") or "The file does not load")))
        for test in tests:
            place, failures = test.get("location") or {}, test.get("failureMessages") or []
            found.append(Ran(
                path, (*test["ancestorTitles"], test["title"]), _RESULTS.get(test["status"], "SKIP"), (test.get("duration") or 0) / 1000,
                _said("\n".join(failures)), max(place["line"] - 1, 0) if place.get("line") else None,
            ))
    return found


def known_to_vitest(flags: list[str], version: str) -> list[str]:
    found = re.match(r"(\d{1,6})\.(\d{1,6})", version)
    has = (int(found[1]), int(found[2])) if found else max(_VITEST_SINCE.values())
    return [flag for flag in flags if _VITEST_SINCE.get(flag.partition("=")[0], (0, 0)) <= has]


def of_events(lines: Iterable[str], root: pathlib.Path, folder: pathlib.Path) -> list[Ran]:
    """What node_reporter.mjs writes: a line for each test, its groups' behind it. `folder`: where node ran."""
    found, above = [], {}
    for event in map(json.loads, reversed(list(lines))):
        name, depth = event["name"], event["nesting"]
        above = {level: other for level, other in above.items() if level < depth} | {depth: name}
        path = shown(pathlib.PurePath(event["file"]), root)
        if event["failure"] == "subtestsFailed" or (event["group"] and event["ok"]):
            continue
        if pathlib.PurePath(name) in (pathlib.PurePath(event["file"]), pathlib.PurePath(shown(pathlib.PurePath(event["file"]), folder))):  # with `\\` on Windows
            if not event["ok"]:
                found.append(Ran(path, (), "ERROR", said=_said(event["said"])))
            continue
        result = "SKIP" if event["left_out"] else "OK" if event["ok"] else "FAIL"
        names = tuple(above[level] for level in sorted(above))
        found.append(Ran(path, names, result, event["ms"] / 1000, _said(event["said"]), event["line"] - 1 if event["line"] else None))
    return found[::-1]


def _said(text: str) -> str:
    return strip_ansi(text).strip()[:MAX_OUTPUT_CHARS]


def results_of(ran: Iterable[Ran], written: Iterable[Written]) -> Iterator[tuple[TestResult, Written]]:
    """Each with the test as it can be chosen again; one of a table is a case of the test that has it."""
    written = list(written)
    by_id = {test.id: test for test in written}
    by_place = {(test.path, test.line): test for test in written if test.several}
    for each in ran:
        of = by_place.get((each.path, each.line)) if each.line is not None else None
        id = id_of(of.id, [_case(each, of)]) if of else id_of(each.path, each.names)
        known = by_id.get(id)
        line = each.line if each.line is not None else known.line if known else 0
        yield (
            TestResult(id, each.result, each.seconds, each.said, message=_first_line(each.said), written_at=(each.path, line)),
            known or Written(id, each.path, line, each.names),
        )


def _case(ran: Ran, of: Written) -> str:
    return ran.names[-1] if ran.names[:-1] == of.names[:-1] else " ".join(ran.names)


def _first_line(said: str) -> str:
    return said.partition("\n")[0]


def of_script(id: str, ended_well: bool, output: Iterable[str], seconds: float) -> TestResult:
    said = "" if ended_well else "\n".join(output).strip()[-MAX_OUTPUT_CHARS:]
    return TestResult(id, "OK" if ended_well else "FAIL", seconds, said)


def read_tests(
    paths: Iterable[str], framework: Framework, words: list[str], read: Callable[[str], str | None], inside: Callable[[str], str] = str
) -> list[Written]:
    """`inside`: a path as its package names it."""
    files = (path for path in paths if framework.is_test_file(inside(path), words) and "node_modules" not in path.split("/"))
    return [test for path in files if (text := read(path)) is not None for test in tests_of(path, text)]
