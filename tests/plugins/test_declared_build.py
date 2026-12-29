"""A build system that a small file describes, run with a program of the test's own."""

import os
import sys

import pytest

from candide.core import build_system as kinds, machine
from candide.core.build_system import build_system
from candide.core.plugins import _found
from candide.core.setup import Page, Typed
from candide.core.trust import user_settings
from candide.plugins import declared_build
from candide.plugins.toolchain import ToolError
from conftest import write_program
from plugins.test_fpga import new_core
from tests_helpers_toolchain import facts, until, write

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the program of the test is a script")


@pytest.fixture(autouse=True)
def _leaves_no_build_system_behind(monkeypatch):
    """A build system that a test added is not the other tests'."""
    monkeypatch.setattr(kinds, "_KINDS", dict(kinds._KINDS))


# Says what it is asked in `asked`, with what it was given to run with in `environment`, prints what `said` holds, and
# writes the report of the tests as JUnit.
MINEBUILD = '''
import os, pathlib, sys
here, args = pathlib.Path(__file__).parent, sys.argv[1:]
with open(here / "asked", "a") as asked:
    print(*args, file=asked)
with open(here / "environment", "a") as environment:
    print(os.environ.get("MINE_WORD", ""), file=environment)
if "--list" in args and (here / "names").exists():
    print((here / "names").read_text(), end="")
said = here / "said"
text = said.read_text() if said.exists() else ""
print(text, end="")
if "test" in args and (here / "report.xml").exists():
    folder = pathlib.Path("build", "test-results")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.xml").write_text((here / "report.xml").read_text())
sys.exit(1 if "error:" in text else 0)
'''

# The project's own wrapper: it says what it is asked, where it is, and nothing else.
WRAPPER = '''
import pathlib, sys
with open(pathlib.Path(__file__).parent / "asked", "a") as asked:
    print(*sys.argv[1:], file=asked)
'''

INSTALL = 'install = "uv tool install minebuild"\n'

# What the user's own build system says: a file of the user's, which the test writes.
MINE = (
    'title = "Mine"\nfiles = ["Minefile"]\nunless = ["package.json"]\nprogram = "minebuild"\nabout = "Builds Mine projects"\n'
    + INSTALL
    + """
[commands]
build = ["-j{jobs}"]
build_target = ["-j{jobs}", "{target}"]
clean = ["-c"]
test = ["test"]
test_one = ["test", "{test}"]
check = ["lint"]

[targets]
command = ["--list"]
pattern = '^(?P<name>\\S+)'
names = ["all"]
runs = ["run", "{target}"]

[tests]
pattern = '^(?P<result>ok|FAILED|skipped) (?P<name>.+)$'
passed = ["ok"]
skipped = ["skipped"]
junit = ["build/test-results/**/*.xml"]

[problems]
patterns = ['^(?P<file>[^:]+):(?P<line>\\d+): (?P<severity>error|warning): (?P<message>.+)$']
"""
)

REPORT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="2">
  <testsuite name="mine" tests="2">
    <testcase name="four" time="0.25"/>
    <testcase name="five" time="0.5"><failure message="no"/></testcase>
  </testsuite>
</testsuites>
"""

OLD_REPORT = REPORT.replace('name="four"', 'name="old"').replace('name="five"', 'name="older"')

_ALL = ("folders", "model", "tests", "build", "build_target", "test", "test_one", "cancel", "check", "wipe_rebuild")


@pytest.fixture
def bin(tmp_path, monkeypatch):
    """The program of the user's build system, which logs what it is asked."""
    folder = tmp_path / "bin"
    folder.mkdir()
    write_program(folder, "minebuild", MINEBUILD)
    monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)
    monkeypatch.setattr(machine, "processors", lambda: 4)
    return folder


@pytest.fixture
def mine(bin):
    """The build system, in the user's own folder, as a file of theirs."""
    _user_build("mine", MINE)
    return bin


def _user_build(name, text):
    folder = user_settings() / "builds"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toml").write_text(text, encoding="utf-8")


def _project(tmp_path, files=None, trusted=True, name="project"):
    root = tmp_path / name
    root.mkdir()
    return write(root, {"Minefile": "", **(files or {})}, trusted=trusted)


def _opened(root):
    core = new_core(root)
    core.add_teardown(declared_build.activate(core) or (lambda: None))
    return core


def _asked(bin):
    log = bin / "asked"
    return log.read_text().splitlines() if log.exists() else []


def _environments(bin):
    log = bin / "environment"
    return log.read_text().splitlines() if log.exists() else []


def _said(bin, text):
    (bin / "said").write_text(text, encoding="utf-8")


def _targets(core):
    return until(lambda: (model := core.commands.run("mine.model")) and model.targets and model)


def _registered(core):
    return {info.name for info in core.commands.list() if info.name.startswith("mine.")}


def test_a_build_and_the_line_of_its_errors(bin, mine, tmp_path):
    _said(bin, "src/app.c:3: error: no name\nsrc/app.c:9: warning: unused\n")
    core = _opened(_project(tmp_path))
    assert build_system(core) == "mine"
    result = core.commands.run("mine.build")
    assert (result.exit_code, result.errors, result.warnings) == (1, 1, 1)
    assert result.command.endswith("minebuild -j4") and "-j4" in _asked(bin)
    rows = until(lambda: facts(core, "diagnostic"))
    assert [(row["path"], row["start_line"]) for row in rows] == [("src/app.c", 2), ("src/app.c", 8)]


def test_what_there_is_to_build_and_what_runs_one(bin, mine, tmp_path):
    (bin / "names").write_text("app\nlib\n", encoding="utf-8")
    core = _opened(_project(tmp_path))
    model = _targets(core)
    assert [(target.name, target.command[1:]) for target in model.targets] == [
        ("all", ("run", "all")),
        ("app", ("run", "app")),
        ("lib", ("run", "lib")),
    ]
    assert "--list" in _asked(bin) and all(target.command[0].endswith("minebuild") for target in model.targets)


def test_a_target_of_its_own_is_asked_with_its_number_of_jobs(bin, mine, tmp_path):
    core = _opened(_project(tmp_path))
    _targets(core)
    assert core.commands.run("mine.build_target", target="app").exit_code == 0
    assert _asked(bin)[-1] == "-j4 app"


def test_clean_deletes_and_then_builds_all_of_it(bin, mine, tmp_path):
    core = _opened(_project(tmp_path))
    assert core.commands.run("mine.wipe_rebuild").exit_code == 0
    assert [said for said in _asked(bin) if said != "--list"][-2:] == ["-c", "-j4"]


def test_the_check_of_the_file_says_what_is_wrong(bin, mine, tmp_path):
    _said(bin, "src/app.c:1: error: it does not begin well\n")
    core = _opened(_project(tmp_path))
    result = core.commands.run("mine.check")
    assert result.errors == 1 and "lint" in _asked(bin)


def test_the_tests_that_the_run_printed_and_wrote(bin, mine, tmp_path):
    (bin / "report.xml").write_text(REPORT, encoding="utf-8")
    root = _project(tmp_path)
    old = root / "build" / "test-results" / "old.xml"
    old.parent.mkdir(parents=True)
    old.write_text(OLD_REPORT, encoding="utf-8")
    os.utime(old, (0, 0))
    _said(bin, "ok one\nFAILED two\n")
    core = _opened(root)
    result = core.commands.run("mine.test")
    assert result.failed_tests == ("five", "two") and result.passed_tests == 2
    model = core.commands.run("mine.model")
    assert [(test.name, test.result, test.duration) for test in model.results] == [
        ("four", "OK", 0.25),
        ("five", "FAIL", 0.5),
        ("one", "OK", 0.0),
        ("two", "FAIL", 0.0),
    ]
    assert core.commands.run("mine.test_one", name="two").failed_tests == ("five", "two") and "test two" in _asked(bin)


def test_nothing_runs_in_a_folder_that_is_not_trusted(bin, mine, tmp_path):
    core = _opened(_project(tmp_path, trusted=False))
    assert core.commands.run("mine.model").targets == ()
    with pytest.raises(ToolError, match="trust"):
        core.commands.run("mine.build")
    assert _asked(bin) == []


def test_a_program_that_is_not_installed_is_said(bin, mine, tmp_path, monkeypatch):
    core = _opened(_project(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    with pytest.raises(ToolError, match="Mine is not installed: File > Set Up Tools says how to get it"):
        core.commands.run("mine.build")


def test_what_set_up_tools_says(bin, mine, tmp_path, monkeypatch):
    core = _opened(_project(tmp_path))
    [check] = core.tool_checks[0]()
    assert (check.title, check.why, check.needed) == ("Mine", "Builds Mine projects", True)
    assert check.found.endswith("minebuild") and check.fix == Typed("uv tool install minebuild")
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    [missing] = core.tool_checks[0]()
    assert missing.missing and missing.title == "Mine"


@pytest.mark.parametrize(("install", "fix"), [("", None), ('install = "https://example.invalid/mine"', Page("https://example.invalid/mine"))])
def test_a_page_to_go_to_rather_than_a_command(bin, tmp_path, install, fix):
    _user_build("mine", MINE.replace(INSTALL, install + ("\n" if install else "")))
    core = _opened(_project(tmp_path))
    [check] = core.tool_checks[0]()
    assert check.fix == fix


def test_only_the_commands_its_file_gives(bin, mine, tmp_path):
    core = _opened(_project(tmp_path))
    assert _registered(core) == {f"mine.{name}" for name in _ALL}


def test_a_file_with_no_other_command_has_no_other(bin, tmp_path):
    _user_build("mine", 'title = "Mine"\nfiles = ["Minefile"]\nprogram = "minebuild"\n\n[commands]\nbuild = []\n')
    core = _opened(_project(tmp_path))
    assert _registered(core) == {f"mine.{name}" for name in ("folders", "model", "tests", "build", "cancel")}


def test_a_project_of_cargo_with_a_justfile_stays_cargos(tmp_path):
    root = _project(tmp_path, {"justfile": "", "Cargo.toml": ""}, name="cargo")
    core = new_core(root)
    core.commands.command("cargo.model")(lambda: None)
    assert build_system(core) == "cargo" and declared_build.activate(core) is None


def test_the_build_systems_written_in_python_are_asked_before_the_files():
    """They are asked before a project's own file, whatever order the install wrote the entry points in: a project with
    a file of its own beside one of theirs is theirs."""
    order = [name for name, _load in _found()]
    assert order.index("declared_build") > max(order.index(name) for name in ("make", "arduino", "platformio", "micropython"))


def test_a_justfile_beside_a_makefile_that_make_does_not_build_is_justs(tmp_path):
    """A Makefile is make's only with C or C++ sources: what make leaves, just claims."""
    root = write(tmp_path / "just", {"justfile": "", "Makefile": "all:\n", "main.py": ""}, trusted=False)
    core = new_core(root)
    assert declared_build.activate(core) is not None and build_system(core) == "just"


def test_a_wrapper_of_the_project_runs_in_place_of_the_program(bin, tmp_path):
    """A Gradle project brings its own: the file of the project is the one its build expects."""
    _user_build("mine", MINE.replace('program = "minebuild"', 'program = "minebuild"\nwrapper = "gradlew"'))
    root = _project(tmp_path)
    write_program(root, "gradlew", WRAPPER)
    core = _opened(root)
    result = core.commands.run("mine.build")
    assert result.exit_code == 0 and result.command.endswith(f"{(root / 'gradlew').resolve()} -j4")
    assert "-j4" in (root / "asked").read_text().splitlines()
    [check] = core.tool_checks[0]()
    assert check.found == str((root / "gradlew").resolve())


def test_every_name_it_is_asked_to_run_is_run(bin, mine, tmp_path):
    _said(bin, "ok one\nFAILED two\n")
    core = _opened(_project(tmp_path))
    result = core.commands.run("mine.test", names=["one", "two"])
    assert [said for said in _asked(bin) if said != "--list"] == ["test one", "test two"]
    assert (result.failed_tests, result.passed_tests) == (("two",), 1)


def test_a_file_with_no_command_for_one_test_says_so(bin, tmp_path):
    _user_build("mine", MINE.replace('test_one = ["test", "{test}"]\n', ""))
    core = _opened(_project(tmp_path))
    with pytest.raises(ToolError, match="Mine cannot run one test"):
        core.commands.run("mine.test", names=["two"])


def test_what_a_clean_says_is_no_build_of_the_project(bin, mine, tmp_path):
    """Its lines say nothing of the sources: they are not read, and a history of builds keeps no clean."""
    _said(bin, "src/app.c:3: error: no name\n")
    core = _opened(_project(tmp_path))
    result = core.commands.run("mine.wipe_rebuild")
    assert result.exit_code == 1 and facts(core, "diagnostic") == []


def test_what_the_file_gives_the_program_to_run_with(bin, tmp_path):
    _user_build("mine", MINE + '\n[environment]\nMINE_WORD = "hello {jobs}"\n')
    core = _opened(_project(tmp_path))
    assert core.commands.run("mine.build").exit_code == 0
    assert set(_environments(bin)) == {"hello 4"}


def test_not_a_project_that_has_one_of_the_files_it_rules_out(bin, mine, tmp_path):
    root = _project(tmp_path, {"package.json": "{}"})
    core = new_core(root)
    assert build_system(core) is None and declared_build.activate(core) is None


def test_a_changed_file_of_its_own_makes_it_look_again(bin, mine, tmp_path):
    (bin / "names").write_text("app\n", encoding="utf-8")
    root = _project(tmp_path)
    core = _opened(root)
    assert [target.name for target in _targets(core).targets] == ["all", "app"]
    (bin / "names").write_text("app\nlib\n", encoding="utf-8")
    core.workspace._tell([(str(root / "Minefile"), "modified")])
    until(lambda: [target.name for target in core.commands.run("mine.model").targets] == ["all", "app", "lib"])


def test_a_file_of_the_user_that_cannot_be_used_is_said(bin, tmp_path):
    _user_build("mine", MINE.replace("pattern = '^(?P<name>\\S+)'", "pattern = '^(?P<nom>\\S+)'"))
    core = new_core(_project(tmp_path))
    assert declared_build.activate(core) is None
    ((file, why),) = core.plugin_failures
    assert file == "builds/mine.toml" and "no group named name" in why
