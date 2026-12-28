"""What a build system's file says, and what it means, without running any program."""

import pytest

from candide.core.build_system import BuildKind
from candide.plugins.declared_builds import declared_builds, filled, kind_of, problems_in, project_of, results_in, target_names
from candide.core.location import Position

FILE = "Minefile"

MINIMAL = """
title = "Mine"
files = ["Minefile"]
program = "mine"

[commands]
build = []
"""

TARGETS = """
[targets]
command = ["--list"]
pattern = '^(?P<name>\\S+)'
names = ["all"]
runs = ["run", "{target}"]
"""

TESTS = """
[tests]
pattern = '^(?P<result>ok|FAILED|skipped) (?P<name>.+)$'
passed = ["ok"]
skipped = ["skipped"]
junit = ["build/test-results/**/*.xml"]
"""

PROBLEMS = r"""
[problems]
patterns = [
  '^(?P<file>[^:]+):(?P<line>[0-9]+): (?P<severity>error|warning): (?P<message>.+)$',
  '^(?P<file>[^:]+):(?P<line>[0-9]+):(?P<column>[0-9]+): error: (?P<message>.+)$',
]
"""

LOOSE_PROBLEMS = r"""
[problems]
patterns = ['^(?P<file>[^:]+):(?P<line>\S+): (?P<message>.+)$']
"""

JUNIT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="3">
  <testsuite name="s" tests="3">
    <testcase name="one" classname="c" time="1.5"/>
    <testcase name="five" time="0.5">
      <failure message="no"><![CDATA[boom]]></failure>
    </testcase>
    <testcase name="six" time="0.1"><skipped/></testcase>
  </testsuite>
</testsuites>
"""


@pytest.fixture
def own(tmp_path, monkeypatch):
    """A file of the user's, in the folder their own build systems go to."""
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path / "settings"))

    def write(name, text):
        folder = tmp_path / "settings" / "builds"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.toml").write_text(text, encoding="utf-8")

    return write


def _said(commands: str = "build = []", more: str = "", before: str = "") -> str:
    """A file of the user's: the title, the files and the program of one, then what `before` and `more` add."""
    return f'title = "Mine"\nfiles = ["{FILE}"]\nprogram = "mine"\n{before}\n[commands]\n{commands}\n{more}'


def _build(write, more: str = "", before: str = ""):
    write("mine", _said(more=more, before=before))
    builds, wrong = declared_builds()
    assert wrong == []
    return builds["mine"]


def test_ours_are_read_too_and_are_all_right(own):
    own("mine", MINIMAL)
    builds, wrong = declared_builds()
    assert set(builds) == {"just", "scons", "zig", "mine"} and wrong == []


def test_a_build_system_of_the_user_is_one_like_ours(own):
    build = _build(own)
    assert (build.title, build.files, build.program) == ("Mine", [FILE], "mine")
    assert build.commands.build == [] and build.targets.names == [] and build.problems.patterns == []


def test_a_file_of_the_project_that_runs_in_place_of_the_program(own):
    """A Gradle project brings its own: the wrapper is a file of the project, so it is its name alone."""
    build = _build(own, before='wrapper = "gradlew"')
    assert build.wrapper == "gradlew"
    assert _build(own).wrapper == ""


def test_what_it_gives_the_program_to_run_with(own):
    build = _build(own, more='\n[environment]\nMINE_WORD = "hello"\nOTHER = "1"\n')
    assert build.environment == {"MINE_WORD": "hello", "OTHER": "1"}
    assert _build(own).environment == {}


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ('title = "Mine"\nprogram = "mine"\n[commands]\nbuild = []\n', "files"),
        ('title = "Mine"\nfiles = []\nprogram = "mine"\n[commands]\nbuild = []\n', "files is empty"),
        (_said(commands=""), "build"),
        (_said('build = ["-j{jobs}", "{nope}"]'), "{nope}"),
        (_said('build = ["{nope"]'), "not closed"),
        (_said(more='\n[targets]\ncommand = ["--list"]\n'), "pattern"),
        (_said(more="\n[targets]\npattern = '^(?P<name>['\n"), "does not compile"),
        (_said(more="\n[targets]\npattern = '^(?P<nom>\\S+)'\n"), "no group named name"),
        (_said(more="\n[tests]\npattern = '^(?P<name>.+)$'\n"), "no group named result"),
        (_said(more="\n[problems]\npatterns = ['^(?P<file>.+):(?P<line>[0-9]+)$']\n"), "no group named message"),
        (_said(more='\n[tests]\njunit = ["/tmp/x.xml"]\n'), "path in the project"),
        (_said(before='wrapper = "./gradlew"'), "name of a file of the project"),
        (_said(more='\n[environment]\nMINE_WORD = "{nope}"\n'), "{nope}"),
        (_said(before='colour = "red"'), "not one of the keys"),
    ],
)
def test_a_file_that_cannot_be_used_says_why(own, text, said):
    own("mine", text)
    builds, wrong = declared_builds()
    ((file, why),) = wrong
    assert file == "builds/mine.toml" and said in why and "\n" not in why
    assert "mine" not in builds


def test_the_project_of_a_folder_is_the_first_whose_file_is_there(own, tmp_path):
    own("mine", MINIMAL)
    builds, _wrong = declared_builds()
    assert project_of(builds, tmp_path) == ""
    (tmp_path / FILE).write_text("", encoding="utf-8")
    assert project_of(builds, tmp_path) == "mine"
    (tmp_path / "build.zig").write_text("", encoding="utf-8")
    assert project_of(builds, tmp_path) == "zig"


def test_not_a_project_that_has_one_of_the_files_it_rules_out(own, tmp_path):
    own("mine", _said(before='unless = ["package.json"]'))
    builds, _wrong = declared_builds()
    (tmp_path / FILE).write_text("", encoding="utf-8")
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    assert project_of(builds, tmp_path) == ""


def test_what_candide_can_do_with_its_projects(own):
    assert kind_of(_build(own)) == BuildKind("Mine", frozenset({"toolchain"}))


def test_what_candide_can_do_with_all_of_it(own):
    own("mine", _said(commands='build = ["-j{jobs}"]\nbuild_target = ["-j{jobs}", "{target}"]\nclean = ["-c"]\ntest = ["test"]\ncheck = ["lint"]', more=TARGETS))
    builds, _wrong = declared_builds()
    assert kind_of(builds["mine"]) == BuildKind("Mine", frozenset({"toolchain", "targets", "tests", "check", "wipe"}))
    assert kind_of(builds["scons"]) == BuildKind("SCons", frozenset({"toolchain", "wipe"}))


def test_the_words_with_what_is_known_filled_in():
    assert filled(["-j{jobs}", "{target}", "--test={test}", "--all"], jobs="8", target="app") == ["-j8", "app", "--test={test}", "--all"]


def test_what_there_is_to_build_and_what_a_run_of_the_names_gives(own):
    build = _build(own, more=TARGETS)
    assert target_names(build, [""]) == ("all",)
    assert target_names(build, ["app", "lib"]) == ("all", "app", "lib")


def test_just_names_all_of_its_recipes_on_one_line():
    builds, _wrong = declared_builds()
    assert target_names(builds["just"], ["build test deploy\n"]) == ("build", "test", "deploy")


def test_what_the_program_says_is_on_the_line_it_names(own, tmp_path):
    build = _build(own, more=PROBLEMS)
    lines = ["src/a.c:3: error: no name", "the build stops here", "lib/b.c:9: warning: unused"]
    found = problems_in(build, lines, tmp_path, tmp_path)
    assert [(fact.kind, fact.location.path, fact.location.range.start.line, fact.message) for fact in found] == [
        ("diagnostic", "src/a.c", 2, "no name"),
        ("diagnostic", "lib/b.c", 8, "unused"),
    ]
    assert [fact.data["severity"] for fact in found] == ["error", "warning"] and found[0].data["notes"] == []


def test_a_column_is_where_the_pattern_puts_it(own, tmp_path):
    build = _build(own, more=PROBLEMS)
    [fact] = problems_in(build, ["src/a.c:7:5: error: undeclared"], tmp_path, tmp_path)
    at = fact.location.range.start
    assert (at, fact.data["column"], fact.message) == (Position(6, 4), 4, "undeclared")


def test_a_match_whose_line_is_no_number_is_no_problem_of_a_file(own, tmp_path):
    """A pattern that lets anything through where the line goes says nothing of a line: that match is passed over."""
    build = _build(own, more=LOOSE_PROBLEMS)
    found = problems_in(build, ["src/a.c:x: no line", "src/b.c:3: no name"], tmp_path, tmp_path)
    assert [(fact.location.path, fact.location.range.start.line, fact.message) for fact in found] == [
        ("src/b.c", 2, "no name"),
    ]


def test_a_file_out_of_the_project_keeps_its_whole_path(own, tmp_path):
    build = _build(own, more=PROBLEMS)
    [fact] = problems_in(build, ["/usr/include/x.h:1: error: y"], tmp_path, tmp_path)
    assert fact.location.path == "/usr/include/x.h"


def test_what_a_run_of_the_tests_printed_and_wrote(own):
    """A test of a JUnit file is named as its class and it: two classes have tests of the same name. Printed too, it counts once."""
    build = _build(own, more=TESTS)
    results = results_in(build, ["ok one", "FAILED two", "skipped three", "a line of its own"], [JUNIT])
    assert [(result.name, result.result, result.duration) for result in results] == [
        ("c.one", "OK", 1.5),
        ("five", "FAIL", 0.5),
        ("six", "SKIP", 0.1),
        ("two", "FAIL", 0.0),
        ("three", "SKIP", 0.0),
    ]


@pytest.mark.parametrize("text", ["<!DOCTYPE tests [<!ENTITY x 'y'>]><testsuites/>", "<!ENTITY x 'y'><testsuites/>", "<testsuites>"])
def test_a_file_that_is_not_one_is_not_read(own, text):
    build = _build(own, more=TESTS)
    assert results_in(build, [], [text]) == ()
