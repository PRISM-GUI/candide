"""The project's pytest tests: what `candide_pytest` (in pytest's process) reports, merged into
what was known, and turned into facts. Pure: no process, no file."""

from __future__ import annotations

import ast
import json
import pathlib
import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass, replace

from candide.core import packages_named
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.workspace import names_a_project_file
from candide.plugins.compiler_output import shown

SOURCE = "pytest"
FAILURES = "pytest.failures"  # the failing lines, as problems
BAD = ("FAIL", "ERROR")
_PASSED = ("OK", "EXPECTEDFAIL")


@dataclass(frozen=True)
class Test:
    __test__ = False  # one of the project's tests, not one of ours

    id: str  # pytest's: "tests/test_a.py::TestB::test_c[1]"; a file alone when it does not load
    path: str  # where it is written; a test inherited from a class elsewhere is not in its id's file
    line: int = 0  # from 0
    result: str = ""  # "" when it never ran; else as Meson: OK, FAIL, ERROR, SKIP, EXPECTEDFAIL
    seconds: float = 0.0
    message: str = ""
    failed_at: tuple[str, int] | None = None  # the innermost line of the project it failed on

    @property
    def bad(self) -> bool:
        return self.result in BAD

    @property
    def broken(self) -> bool:
        """A file that does not load, standing for the tests in it."""
        return "::" not in self.id


Tests = Mapping[str, Test]


_SECTION = re.compile(r"_{3,} (.+?) _{3,}")
_NEXT_PART = re.compile(r"={3,} .+ ={3,}")


def section_of(lines: Iterable[str], id: str) -> str:
    """What pytest printed about one failed test: its code, the values and the traceback. "" when it is not
    there, or when tests of two files have that name: pytest's titles do not tell them apart."""
    name = ".".join(_names_of(id)[1:])
    titles = (name, f"ERROR at setup of {name}", f"ERROR at teardown of {name}") if name else (f"ERROR collecting {id}",)
    found, inside = [], False
    for line in lines:
        if section := _SECTION.fullmatch(line.strip()):
            inside = section[1] in titles
            if inside:
                found.append([])
        elif _NEXT_PART.fullmatch(line.strip()):
            inside = False
        if inside:
            found[-1].append(line)
    return "\n".join(found[0]) if len(found) == 1 else ""


def file_of(id: str) -> str:
    return id.partition("::")[0]


def _names_of(id: str) -> list[str]:
    """The file, its classes, then the test with its parameters, whose text may have "::" too."""
    head, bracket, parameters = id.partition("[")
    if "::" not in head:  # a file with a bracket in its name
        return id.split("::")
    *owners, test = head.split("::")
    return [*owners, f"{test}{bracket}{parameters}"]


def parts(id: str) -> list[str]:
    """The id of each level: the file, its classes, the test, then its parameters."""
    names = _names_of(id)
    levels = ["::".join(names[: count + 1]) for count in range(len(names))]
    test, bracket, parameters = names[-1].partition("[")
    return [*levels[:-1], "::".join([*names[:-1], test]), id] if len(names) > 1 and bracket and parameters else levels


def under(id: str, chosen: str) -> bool:
    """Whether running `chosen` (a folder, a file, a class, a test) runs test `id`."""
    return id == chosen or id.startswith((f"{chosen}::", f"{chosen}[", f"{chosen}/"))


def records(lines: Iterable[str]) -> list[dict]:
    found = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            found.append(record)
    return found


def reported(known: Tests, record: dict, root: pathlib.Path) -> dict[str, Test]:
    """The tests one record tells of, each with its new state."""
    kind = record.get("kind")
    if kind == "found":
        tests = (Test(id, shown(pathlib.PurePath(path), root), line) for id, path, line in record["tests"])
        return {test.id: _moved(known.get(test.id), test) for test in tests}
    if kind == "broken":
        id = record["id"]
        place = _place(record["places"], root)
        return {id: Test(id, file_of(id), place[1] if place else 0, "ERROR", 0.0, record["message"], place)}
    if kind == "result":
        path = shown(pathlib.PurePath(record["path"]), root)
        failed = record["result"] in BAD
        return {
            record["id"]: Test(
                record["id"], path, record["line"], record["result"], record["seconds"], record["message"],
                _place(record["places"], root) if failed else None,
            )
        }
    return {}


def _moved(known: Test | None, found: Test) -> Test:
    """A test found again keeps its last result; its line may have changed."""
    return found if known is None else replace(known, path=found.path, line=found.line)


def without_gone(known: Tests, seen: set[str], chosen: Iterable[str]) -> dict[str, Test]:
    """`known` less the tests `chosen` covers (all of them when empty) that pytest did not see."""
    chosen = tuple(chosen)
    covered = lambda id: not chosen or any(under(id, each) for each in chosen)
    return {id: test for id, test in known.items() if id in seen or not covered(id)}


def passed_since(before: Tests, now: Tests) -> list[str]:
    """Those that ran and passed. One that took the very same time again is not seen."""
    ended = lambda test: None if test is None else (test.result, test.seconds)
    return [id for id, test in now.items() if test.result in _PASSED and ended(before.get(id)) != ended(test)]


def _place(places: list, root: pathlib.Path) -> tuple[str, int] | None:
    for path, line in reversed(places):
        relative = shown(pathlib.PurePath(path), root)
        if names_a_project_file(relative) and "site-packages" not in relative.split("/"):
            return relative, line
    return None


def counts(tests: Iterable[Test]) -> str:
    """ "2 failed, 40 passed, 1 skipped, 3 not run"; "" with no test."""
    named = {"FAIL": "failed", "ERROR": "failed", "OK": "passed", "EXPECTEDFAIL": "passed", "SKIP": "skipped"}
    found = [named.get(test.result, "not run") for test in tests]
    return ", ".join(
        f"{found.count(name)} {name}" for name in ("failed", "passed", "skipped", "not run") if name in found
    )


def modules_not_found(tests: Iterable[Test], built: Container[str] = ()) -> tuple[str, ...]:
    """The modules whose absence made some of `tests` fail."""
    return packages_named.modules_not_found((test.message for test in tests if test.bad), built)


def written_at(text: str, path: str, line: int) -> str | None:
    """The test that `text`, the content of `path`, has at `line`; no need to have asked pytest for its tests."""
    try:
        inside = ast.parse(text).body
    except (SyntaxError, ValueError, RecursionError):
        return None
    names = [path]
    while (part := next((each for each in inside if _covers(each, line + 1)), None)) is not None:
        names.append(part.name)
        if not isinstance(part, ast.ClassDef):
            return "::".join(names) if part.name.startswith("test") else None
        inside = part.body
    return None


def _covers(part: ast.stmt, line: int) -> bool:
    if not isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return False
    first = min([part.lineno, *(each.lineno for each in part.decorator_list)])
    return first <= line <= part.end_lineno


def _at(line: int) -> Range:
    return Range(Position(line, 0), Position(line, 0))


def fact_of(test: Test) -> Fact:
    data = {"name": test.id, "duration": test.seconds, "message": test.message, "failed_at": test.failed_at}
    return Fact("test", Location(test.path, _at(test.line)), SOURCE, None, test.result, test.seconds, data)


def from_facts(facts: Iterable[Fact]) -> dict[str, Test]:
    """The tests as last saved. The folder's own file: a cloned project could ship one, so what
    does not look like a test of this project is left out."""
    tests = (_saved(fact) for fact in facts if fact.source == SOURCE)
    return {test.id: test for test in tests if test is not None}


def _saved(fact: Fact) -> Test | None:
    data = fact.data or {}
    id, message, place = data.get("name"), data.get("message"), data.get("failed_at")
    if not isinstance(id, str) or not isinstance(message, str) or id.startswith("-"):
        return None
    if not names_a_project_file(file_of(id)) or not names_a_project_file(fact.location.path):
        return None
    match place:
        case [str(path), int(line)] if names_a_project_file(path):
            failed_at = (path, line)
        case _:
            failed_at = None
    line = fact.location.range.start.line
    return Test(id, fact.location.path, line, fact.message, fact.value or 0.0, message, failed_at)


def problems(tests: Iterable[Test]) -> dict[str, list[Fact]]:
    """The failures as problems, by file: on the failing line, else on the test's own. Tests that fail there for one reason are one problem."""
    together: dict[tuple[str, int, str], list[str]] = {}
    for test in tests:
        if test.bad:
            place = test.failed_at or (test.path, test.line)
            together.setdefault((*place, test.message or test.result), []).append(_names_of(test.id)[-1])
    by_path: dict[str, list[Fact]] = {}
    for (path, line, said), names in together.items():
        fact = Fact("diagnostic", Location(path, _at(line)), FAILURES, None, f"{_first_of(names)}: {said}", data={"severity": "error"})
        by_path.setdefault(path, []).append(fact)
    return by_path


def _first_of(names: list[str]) -> str:
    more = len(names) - 1
    return names[0] if not more else f"{names[0]} and {more} other test{'s' if more > 1 else ''}"


def at_line(tests: Iterable[Test], path: str, line: int) -> str | None:
    """The test written at or above `line` of `path`, all its parameters together."""
    above = [test for test in tests if test.path == path and test.line <= line and not test.broken]
    if not above:
        return None
    test = max(above, key=lambda test: test.line)
    return next((level for level in reversed(parts(test.id)) if not level.endswith("]")), test.id)
