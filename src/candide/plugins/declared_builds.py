"""A build system that a small file describes (`builds/<name>.toml`, in the package or in the user's settings folder): the
files of a project, the words of each command, and how to read what the program answers. Pure, but for reading those files."""

from __future__ import annotations

import pathlib
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterable, Iterator

import pydantic

from candide.core.build_system import BuildKind
from candide.core.extensions import read_all
from candide.core.facts import Fact
from candide.core.files import written_whole
from candide.core.location import Location, Position, Range
from candide.plugins.build_model import TestResult
from candide.plugins.compiler_output import resolve, shown

FOLDER = "builds"
SOURCE = "declared.build"  # where a fact starts: the plugin keeps it under the source of the build it made
_WORDS = ("jobs", "target", "test")  # what a word of a command may be filled with
_NO_ENTITY = ("<!DOCTYPE", "<!ENTITY")  # a file that names one could ask another place for it


class _Strict(pydantic.BaseModel):
    """A file of plain data: a key Candide does not know is a mistake, and what is read cannot change."""

    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)


class Commands(_Strict):
    """What each of Candide's commands runs, without the program: `{jobs}`, `{target}` and `{test}` are filled in."""

    build: list[str]  # `[]` for a program that builds all of it alone, as `just` runs its first recipe
    build_target: list[str] = []
    clean: list[str] = []
    test: list[str] = []
    test_one: list[str] = []
    check: list[str] = []

    @pydantic.model_validator(mode="after")
    def _fills_what_it_names(self):
        for name, words in self.model_dump().items():
            _fills_its_words(f"commands.{name}", words)
        return self


class Targets(_Strict):
    """What there is to build: those the file names, and those a command of the program prints."""

    command: list[str] = []
    pattern: str = ""  # one match a line, or several when the program prints them all on one line
    names: list[str] = []
    runs: list[str] = []  # what runs one: they are in Run Target too

    @pydantic.model_validator(mode="after")
    def _reads_its_lines(self):
        if self.command and not self.pattern:
            raise ValueError("a command of the targets needs the pattern of its lines")
        if self.pattern:
            _checked(self.pattern, ("name",), "targets.pattern")
        return self

    @pydantic.model_validator(mode="after")
    def _fills_what_it_names(self):
        _fills_its_words("targets.command", self.command)
        _fills_its_words("targets.runs", self.runs)
        return self


class Tests(_Strict):
    """What a run of the tests printed, and the files it wrote."""

    pattern: str = ""
    passed: list[str] = []
    skipped: list[str] = []
    junit: list[str] = []  # files it writes, by the pattern of their paths; those older than the run are left out

    @pydantic.model_validator(mode="after")
    def _reads_its_lines(self):
        if self.pattern:
            _checked(self.pattern, ("result", "name"), "tests.pattern")
        return self

    @pydantic.field_validator("junit")
    @classmethod
    def _in_the_project(cls, patterns: list[str]) -> list[str]:
        wrong = [said for said in patterns if written_whole(said) or ".." in pathlib.PurePath(said).parts]
        if wrong:
            raise ValueError(f"junit is a path in the project, and {wrong[0]!r} is not one")
        return patterns


class Problems(_Strict):
    """What puts the program's words on the lines of the project's files, beside the compilers' lines, which are always read."""

    patterns: list[str] = []

    @pydantic.model_validator(mode="after")
    def _reads_its_lines(self):
        for pattern in self.patterns:
            _checked(pattern, ("file", "line", "message"), "problems.patterns")
        return self


class DeclaredBuild(_Strict):
    """One build system, as its file says it."""

    name: str  # the file's own name
    title: str
    files: list[str]  # a project is one of its when one of these is at its top
    unless: list[str] = []  # those that say it is another build system's, when they are there too
    program: str  # what every command starts
    wrapper: str = ""  # a file of the project that runs in its place, as gradlew is the version a Gradle project expects
    about: str = ""  # the line File > Set Up Tools shows
    install: str = ""  # the command the user types to get it, or its https page
    environment: dict[str, str] = {}  # what the program runs with, its words filled in
    commands: Commands
    targets: Targets = pydantic.Field(default_factory=Targets)
    tests: Tests = pydantic.Field(default_factory=Tests)
    problems: Problems = pydantic.Field(default_factory=Problems)

    @pydantic.field_validator("files")
    @classmethod
    def _has_files(cls, files: list[str]) -> list[str]:
        if not files:
            raise ValueError("files is empty")
        return files

    @pydantic.field_validator("title", "program")
    @classmethod
    def _is_said(cls, said: str, info: pydantic.ValidationInfo) -> str:
        if not said.strip():
            raise ValueError(f"{info.field_name} is empty")
        return said

    @pydantic.field_validator("wrapper")
    @classmethod
    def _is_a_name_of_a_file(cls, said: str) -> str:
        if said and pathlib.PurePath(said).name != said:
            raise ValueError("wrapper is the name of a file of the project, without a folder")
        return said

    @pydantic.field_validator("environment")
    @classmethod
    def _fills_its_values(cls, said: dict[str, str]) -> dict[str, str]:
        _fills_its_words("environment", said.values())
        return said

    def finds(self, root: pathlib.Path) -> bool:
        """Whether a project in `root` is one of its."""
        return any((root / name).is_file() for name in self.files) and not any((root / name).is_file() for name in self.unless)


def declared_builds() -> tuple[dict[str, DeclaredBuild], list[tuple[str, str]]]:
    """Those of the package and those of the user's, by name; and the files of the user that cannot be used, each with why."""
    return read_all(FOLDER, _made)


def project_of(builds: dict[str, DeclaredBuild], root: pathlib.Path) -> str:
    """The name of the first build system whose file the project has, and none of those it says it is not; "" for none."""
    return next((name for name, build in builds.items() if build.finds(root)), "")


def kind_of(build: DeclaredBuild) -> BuildKind:
    """What Candide can do with its projects, from what its file gives."""
    can = ["toolchain"]
    can += ["targets"] if build.targets.runs else []
    can += ["tests"] if build.commands.test else []
    can += ["check"] if build.commands.check else []
    can += ["wipe"] if build.commands.clean else []
    return BuildKind(build.title, frozenset(can))


def filled(words: Iterable[str], **values: str) -> list[str]:
    """The words with `{jobs}`, `{target}` and `{test}` filled in; one that nothing fills keeps its name."""
    return [word.format_map(_Filled(values)) for word in words]


def target_names(build: DeclaredBuild, lines: Iterable[str]) -> tuple[str, ...]:
    """What there is to build: those the file names, then those its command printed, each once."""
    printed = [match["name"] for line in lines for match in re.finditer(build.targets.pattern, line)] if build.targets.pattern else []
    return tuple(dict.fromkeys([*build.targets.names, *printed]))


def problems_in(build: DeclaredBuild, lines: Iterable[str], folder: pathlib.Path, root: pathlib.Path) -> list[Fact]:
    """What the file's own patterns say of a run, where its program printed it: `folder` is where it ran, `root` the project."""
    found = (_fact(match, folder, root) for pattern in build.problems.patterns for line in lines for match in re.finditer(pattern, line))
    return [fact for fact in found if fact is not None]


def results_in(build: DeclaredBuild, lines: Iterable[str], junit_texts: Iterable[str]) -> tuple[TestResult, ...]:
    """What the files that a run of the tests wrote say, then what it printed of the others: a test has its class's name in the files only."""
    written = {result.name: result for result in _written(junit_texts)}
    known = {part for name in written for part in (name, name.rpartition(".")[2])}
    printed = {result.name: result for result in _printed(build.tests, lines) if result.name not in known}
    return tuple((written | printed).values())


class _Filled(dict):
    """What a word is filled with; one it does not know is left as it is."""

    def __missing__(self, key: str) -> str:
        return f"{{{key}}}"


def _made(name: str, data: dict) -> DeclaredBuild:
    if "name" in data:
        raise ValueError("name is not a key of a build file: its file names the build system")
    try:
        return DeclaredBuild(name=name, **data)
    except pydantic.ValidationError as error:
        raise ValueError(_said(error)) from error


def _said(error: pydantic.ValidationError) -> str:
    """The first thing that is wrong, in a line, in words."""
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"])
    match first["type"]:
        case "value_error":
            return first["msg"].removeprefix("Value error, ")
        case "missing":
            return f"there is no {where}"
        case "extra_forbidden":
            return f"{where} is not one of the keys of a build file"
    return f"{where} {first['msg'].lower()}"


def _checked(pattern: str, needed: tuple[str, ...], where: str) -> re.Pattern:
    """`pattern`, once it compiles and holds the groups that Candide reads."""
    try:
        compiled = re.compile(pattern)
    except re.error as error:
        raise ValueError(f"{where} does not compile: {error}") from error
    missing = [name for name in needed if name not in compiled.groupindex]
    if missing:
        raise ValueError(f"{where} has no group named {missing[0]}")
    return compiled


def _unknown(word: str) -> str:
    """The first `{word}` of it that Candide cannot fill; "" when it can fill all of them."""
    return next((found for found in re.findall(r"\{([^{}]*)\}", word) if found not in _WORDS), "")


def _fills(word: str) -> bool:
    """Whether its braces are closed."""
    try:
        filled([word], jobs="1", target="a", test="a")
    except (ValueError, IndexError, KeyError):
        return False
    return True


def _fills_its_words(where: str, words: Iterable[str]) -> None:
    """Each `{word}` of them is one Candide fills, and its braces are closed."""
    for word in words:
        if unknown := _unknown(word):
            raise ValueError(f"{where} has an unknown word {{{unknown}}}")
        if not _fills(word):
            raise ValueError(f"{where} has a brace that is not closed, in {word!r}")


def _fact(match: re.Match, folder: pathlib.Path, root: pathlib.Path) -> Fact | None:
    place = _place(match, folder, root)
    if place is None:
        return None
    path, line, column = place
    at = Position(line, column)
    severity = (match.groupdict().get("severity") or "error").lower()
    data = {"severity": severity, "notes": [], "column": column}
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, match["message"], data=data)


def _place(match: re.Match, folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int, int] | None:
    """Where a match points: the path as the window shows it, and 0-based line and column, the compiler's own. None when its
    line is no number: a pattern that lets anything through there says nothing of a file."""
    said = match.groupdict()
    try:
        line, column = max(int(said["line"]) - 1, 0), max(int(said.get("column") or 1) - 1, 0)
    except ValueError:
        return None
    return shown(resolve(said["file"], folder), root), line, column


def _printed(tests: Tests, lines: Iterable[str]) -> Iterator[TestResult]:
    if not tests.pattern:
        return
    for line in lines:
        for match in re.finditer(tests.pattern, line):
            yield TestResult(match["name"], _result_of(tests, match["result"]), 0.0, message=match.groupdict().get("message") or "")


def _result_of(tests: Tests, said: str) -> str:
    """What one word of the output means: the file says which are a pass, and which a skip."""
    if said in tests.skipped:
        return "SKIP"
    return "OK" if said in tests.passed else "FAIL"


def _written(texts: Iterable[str]) -> Iterator[TestResult]:
    for text in texts:
        for case in _cases(text):
            yield _case(case)


def _cases(text: str) -> list[ElementTree.Element]:
    """The test cases of a JUnit file; none of a file that asks for an entity, which could come from elsewhere."""
    if any(said in text for said in _NO_ENTITY):
        return []
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return []
    return [element for element in root.iter() if _tag(element) == "testcase"]


def _tag(element: ElementTree.Element) -> str:
    """Its name, without the namespace that some of them are written in."""
    return element.tag.rpartition("}")[2]


def _case(case: ElementTree.Element) -> TestResult:
    tags = {_tag(child) for child in case}
    outcome = "FAIL" if tags & {"failure", "error"} else "SKIP" if "skipped" in tags else "OK"
    return TestResult(_case_name(case), outcome, _seconds(case.get("time")))


def _case_name(case: ElementTree.Element) -> str:
    """Its name, with the class it is in: two classes have tests of the same name, and they are two tests."""
    name = case.get("name") or ""
    return f"{case.get('classname')}.{name}" if case.get("classname") else name


def _seconds(said: str | None) -> float:
    try:
        return float(said) if said else 0.0
    except ValueError:
        return 0.0
