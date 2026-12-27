"""Finding the commit that broke a test of Meson or CMake, with the real tools, on small C projects."""

import os
import pathlib
import shutil
import time

import pytest

import git_help
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import breaking_commit
from candide.plugins.breaking_build import borrowed
from candide.plugins.cmake_model import answer_of_test as ctest_said
from candide.plugins.meson_model import answer_of_test as meson_said
from candide.plugins.meson_model import setup_arguments

NEEDS_TOOLS = pytest.mark.skipif(not all(map(shutil.which, ("meson", "cmake", "ninja", "cc"))), reason="needs meson, cmake, ninja and cc")
NAME = "check"
PASSES, FAILS, DOES_NOT_COMPILE, NOT_YET = "passes", "fails", "does not compile", "not yet"
BROKEN_BUILD = "a broken build file"
FAILS_STILL = "compiles again, and fails"
_CODES = {PASSES: 0, FAILS: 1, NOT_YET: 1, DOES_NOT_COMPILE: 1, FAILS_STILL: 1}
BROKEN_C = "int main(void) { return nope; }\n"
_MESON = "project('demo', 'c')\n"
_CMAKE = "cmake_minimum_required(VERSION 3.20)\nproject(demo C)\nenable_testing()\n"


def _program(exit_code: int) -> str:
    return f"int main(void) {{ return {exit_code}; }}\n"


def _build_file(system: str, with_test: bool) -> str:
    """The project's file of a commit, whose test `check` runs `check.c` when `with_test`."""
    if system == "meson":
        return _MESON + ("test('check', executable('check', 'check.c'))\n" if with_test else "")
    return _CMAKE + ("add_executable(check check.c)\nadd_test(NAME check COMMAND check)\n" if with_test else "")


def _file_of(system: str) -> str:
    return "meson.build" if system == "meson" else "CMakeLists.txt"


def _files(system: str, what: str) -> dict[str, str]:
    """The files of one commit, by what its test says; anything else is a change of no import."""
    if what == BROKEN_BUILD:
        return {_file_of(system): "project('demo'\n" if system == "meson" else "cmake_minimum_required(VERSION 3.20)\nproject(demo C\n"}
    if what not in _CODES:
        return {"notes.txt": what}
    source = BROKEN_C if what == DOES_NOT_COMPILE else _program(_CODES[what])
    return {_file_of(system): _build_file(system, what != NOT_YET), "check.c": source}


def _commit(root: pathlib.Path, files: dict[str, str], message: str) -> None:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git_help.git(root, "add", "-A")
    git_help.git(root, "commit", "--allow-empty", "-m", message)


def _repository(root: pathlib.Path, system: str, said: list[str], folder: str = "") -> pathlib.Path:
    """A repository at `root` whose commits say, oldest first, what `said` names; `folder`, the project, is returned."""
    root.mkdir(parents=True)
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    for what in said:
        files = _files(system, what)
        _commit(root, {path if not folder else f"{folder}/{path}": text for path, text in files.items()}, what)
    return root / folder if folder else root


@pytest.fixture
def opened():
    """The core of a folder, with the plugin even when the installed metadata does not name it yet; closed at the end."""
    cores = []

    def open_it(root):
        core = open_workspace(root)
        if core.breaking is None:
            breaking_commit.activate(core)
        cores.append(core)
        return core

    yield open_it
    for core in cores:
        core.close()


def _set_up(core, system: str, **options) -> None:
    """The user's own build folder, "build", with `options`; its tests are listed before this returns."""
    made = core.commands.run(f"{system}.setup", name="build", **options)
    assert made.exit_code == 0, made
    end = time.monotonic() + 60
    while not _lists(core, system):
        assert time.monotonic() < end, "the build folder's tests were not listed"
        time.sleep(0.05)


def _lists(core, system: str) -> bool:
    model = core.commands.run(f"{system}.model")
    return model is not None and NAME in [test.name for test in model.tests]


def _state(folder: pathlib.Path) -> dict:
    """What the user's folder is: its entries, its test's file, HEAD, its status, and what its build folder holds."""
    build = folder / "build"
    return {
        "entries": sorted(path.name for path in folder.iterdir()),
        "test": (folder / "check.c").read_text(encoding="utf-8"),
        "head": git_help.git(folder, "rev-parse", "HEAD"),
        "status": git_help.git(folder, "status", "--porcelain"),
        "build": sorted(path.name for path in build.iterdir()),
        "built": (build / "build.ninja").stat().st_mtime,
    }


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_the_commit_that_broke_the_test_is_found_and_the_folder_is_left_alone(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [PASSES, PASSES, FAILS, DOES_NOT_COMPILE, FAILS_STILL, "an unrelated change"])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, system)
    (root / "notes.txt").write_text("not committed\n", encoding="utf-8")
    before = _state(root)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    name, found = core.breaking.found
    assert name == NAME and answer == found.said
    assert [commit.subject for commit in found.broke] == [FAILS]
    assert found.passes.subject == PASSES
    assert found.tried >= 4
    assert answer == f"{found.broke[0].sha[:8]} of {found.broke[0].date} broke it: {FAILS}"
    assert (root / "notes.txt").read_text(encoding="utf-8") == "not committed\n"
    assert _state(root) == before


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_a_last_commit_that_does_not_compile_tells_nothing_rather_than_the_result_of_the_one_before(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [PASSES, PASSES, FAILS, DOES_NOT_COMPILE])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, system)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer.startswith("It could not run in a copy of the last commit: ") and "error:" in answer
    assert core.breaking.found[1].broke == ()


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_a_commit_that_does_not_have_the_test_yet_does_not_tell(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [NOT_YET, PASSES, FAILS])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, system)

    core.commands.run("tests.find_breaking_commit", name=NAME)

    found = core.breaking.found[1]
    assert [commit.subject for commit in found.broke] == [FAILS] and found.tried == 2


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_a_commit_whose_build_file_is_broken_does_not_tell_and_the_ones_before_still_do(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [PASSES, BROKEN_BUILD, FAILS, "an unrelated change"])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, system)

    core.commands.run("tests.find_breaking_commit", name=NAME)

    found = core.breaking.found[1]
    assert found.broke[0].subject == FAILS and found.passes.subject == PASSES
    assert found.said.startswith("One of 2 commits broke it, those between could not run it")


MESON_OPTION = "option('x', type: 'boolean', value: false)\n"
MESON_WITH_OPTION = (
    "project('demo', 'c')\nbase = get_option('x') ? '0' : '1'\n"
    "test('check', executable('check', 'check.c', c_args: ['-DRESULT=' + base]))\n"
)
CMAKE_WITH_OPTION = """cmake_minimum_required(VERSION 3.20)
project(demo C)
option(WITH_X "Use X" OFF)
if(WITH_X)
  set(RESULT 0)
else()
  set(RESULT 1)
endif()
enable_testing()
add_executable(check check.c)
target_compile_definitions(check PRIVATE RESULT=${RESULT})
add_test(NAME check COMMAND check)
"""
_OPTION_FILES = {"meson": {"meson.build": MESON_WITH_OPTION, "meson_options.txt": MESON_OPTION}, "cmake": {"CMakeLists.txt": CMAKE_WITH_OPTION}}
_FROM_THE_OPTION = "int main(void) { return RESULT; }\n"


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_the_options_of_the_user_s_build_folder_are_used(opened, tmp_path, system):
    """The test passes at the first commit only with the option the user set up their folder with."""
    root = tmp_path / "repo"
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    _commit(root, {**_OPTION_FILES[system], "check.c": _FROM_THE_OPTION}, PASSES)
    _commit(root, {"check.c": "int main(void) { return RESULT + 1; }\n"}, FAILS)
    Trust().trust(root)
    core = opened(root)
    _set_up(core, system, options=["x=true" if system == "meson" else "WITH_X=ON"])

    core.commands.run("tests.find_breaking_commit", name=NAME)

    assert [commit.subject for commit in core.breaking.found[1].broke] == [FAILS]


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_the_project_in_a_folder_below_the_top_of_its_repository_is_tried_there(opened, tmp_path, system):
    folder = _repository(tmp_path / "repo", system, [PASSES, PASSES, FAILS], folder="sub")
    Trust().trust(folder)
    core = opened(folder)
    _set_up(core, system)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer.endswith(f"broke it: {FAILS}") and [commit.subject for commit in core.breaking.found[1].broke] == [FAILS]


def _history(root: pathlib.Path, commits: list[tuple[str, dict[str, str]]]) -> None:
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    for message, files in commits:
        _commit(root, files, message)


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_an_option_that_is_on_for_everybody_since_a_commit_is_off_before(opened, tmp_path, system):
    """The commit that changed the default is the one, though the build folder is the same for all of them."""
    changed = {"meson": {"meson_options.txt": MESON_OPTION.replace("false", "true")}, "cmake": {"CMakeLists.txt": CMAKE_WITH_OPTION.replace('X" OFF', 'X" ON')}}
    source = {"check.c": "int main(void) { return !RESULT; }\n"}
    _history(tmp_path / "repo", [("old", {**_OPTION_FILES[system], **source}), ("before", {"notes.txt": "b"}), ("on by default", changed[system]), ("after", {"notes.txt": "a"}), ("last", {"notes.txt": "l"})])
    Trust().trust(tmp_path / "repo")
    core = opened(tmp_path / "repo")
    _set_up(core, system)

    core.commands.run("tests.find_breaking_commit", name=NAME)

    found = core.breaking.found[1]
    assert [commit.subject for commit in found.broke] == ["on by default"] and found.passes.subject == "before"


@NEEDS_TOOLS
def test_the_program_of_the_test_is_the_one_it_ran_at_that_commit(opened, tmp_path):
    """Before, the test ran another program, which both commits have: today's alone would leave the other as it was."""
    both = _CMAKE + "add_executable(new check.c)\nadd_executable(old old.c)\nadd_test(NAME check COMMAND PROGRAM)\n"
    _history(tmp_path / "repo", [
        ("fine", {"CMakeLists.txt": both.replace("PROGRAM", "old"), "check.c": _program(1), "old.c": _program(0)}),
        ("breaks the old one", {"old.c": _program(1)}),
        ("another program", {"CMakeLists.txt": both.replace("PROGRAM", "new")}),
        ("last", {"notes.txt": "l"}),
    ])  # fmt: skip
    Trust().trust(tmp_path / "repo")
    core = opened(tmp_path / "repo")
    _set_up(core, "cmake")

    core.commands.run("tests.find_breaking_commit", name=NAME)

    assert [commit.subject for commit in core.breaking.found[1].broke] == ["breaks the old one"]


@NEEDS_TOOLS
def test_why_cmake_cannot_configure_the_last_commit_is_said(opened, tmp_path):
    root = _repository(tmp_path / "repo", "cmake", [PASSES, FAILS])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, "cmake")
    _commit(root, {"CMakeLists.txt": _CMAKE + 'message(FATAL_ERROR "the sky is grey")\n'}, "grey")

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer == "It could not run in a copy of the last commit: CMake Error at CMakeLists.txt:4 (message): the sky is grey"


@NEEDS_TOOLS
@pytest.mark.parametrize("system", ["meson", "cmake"])
def test_what_a_test_installs_goes_in_a_folder_of_the_search(opened, tmp_path, system):
    theirs = tmp_path / "theirs"
    lines = {
        "meson": "install_data('check.c')\ntest('check', find_program('sh'), args: ['-c', 'cd \"$1\" && meson install --no-rebuild', '_', meson.project_build_root()])\n",
        "cmake": 'install(FILES check.c DESTINATION .)\nadd_test(NAME check COMMAND ${CMAKE_COMMAND} --install "${CMAKE_BINARY_DIR}")\n',
    }
    start = {"meson": _MESON, "cmake": _CMAKE}[system]
    root = tmp_path / "repo"
    _history(root, [("installs", {_file_of(system): start + lines[system], "check.c": _program(0)})])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, system, options=[f"prefix={theirs}" if system == "meson" else f"CMAKE_INSTALL_PREFIX={theirs}"])

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert "passes" in answer and not theirs.exists()


@NEEDS_TOOLS
@pytest.mark.skipif(os.name == "nt", reason="Windows does not say who may write in a folder")
def test_what_a_build_refuses_is_refused_here_too(opened, tmp_path):
    """A program of Zephyr below a folder where anybody can put a west workspace: `west` would run what that one says."""
    shared = tmp_path / "shared"
    root = _repository(shared / "app", "cmake", [PASSES, FAILS])
    Trust().trust(root)
    core = opened(root)
    _set_up(core, "cmake")
    _commit(root, {"CMakeLists.txt": _build_file("cmake", True) + "# find_package(Zephyr)\nfind_package(Zephyr QUIET)\n"}, "zephyr")
    (shared / ".west").mkdir()
    shared.chmod(0o777)

    with pytest.raises(ValueError, match="west workspace of another user"):
        core.commands.run("cmake.build")
    assert "west workspace of another user" in core.commands.run("tests.find_breaking_commit", name=NAME)
    assert core.output.last("tests") is None


def test_the_archives_meson_downloaded_are_linked_not_written_to(tmp_path):
    theirs, ours = tmp_path / "packagecache", tmp_path / "search/archives"
    theirs.mkdir()
    (theirs / "zlib.tar.gz").write_text("z")
    assert borrowed(theirs, ours) == ours and (ours / "zlib.tar.gz").read_text() == "z"
    (ours / "new.tar.gz").write_text("n")
    assert [path.name for path in theirs.iterdir()] == ["zlib.tar.gz"]
    assert borrowed(tmp_path / "none", tmp_path / "empty").is_dir()


def test_the_options_of_the_user_s_build_folder_are_read_as_meson_wrote_them():
    text = (
        "[options]\nbuildtype = release\nx = true\nsub:opt = a%b\n\n"
        "[properties]\nnative_file = ['/abs/nat.ini', '/abs/more.ini']\ncross_file = ['/abs/arm.ini']\n"
    )
    assert setup_arguments(text) == [
        "-Dbuildtype=release",
        "-Dx=true",
        "-Dsub:opt=a%b",
        "--native-file=/abs/nat.ini",
        "--native-file=/abs/more.ini",
        "--cross-file=/abs/arm.ini",
    ]


def test_a_cmd_line_file_that_is_no_ini_gives_no_options():
    assert setup_arguments(None) == [] and setup_arguments("") == []
    assert setup_arguments("not an ini at all\n") == []
    assert setup_arguments("[options]\nx = 1\nx = 2\n") == []
    assert setup_arguments("[options]\nx = 1\n[properties]\nnative_file = not a list\n") == ["-Dx=1"]


def test_what_meson_s_test_log_says_of_a_test():
    assert meson_said('{"name": "check", "result": "OK"}\n', NAME) is True
    assert meson_said('{"name": "check", "result": "EXPECTEDFAIL"}\n', NAME) is True
    assert meson_said('{"name": "check", "result": "FAIL"}\n', NAME) is False
    assert meson_said('{"name": "check", "result": "TIMEOUT"}\n', NAME) is False
    assert meson_said('{"name": "check", "result": "UNEXPECTEDPASS"}\n', NAME) is False
    assert meson_said('{"name": "check", "result": "SKIP"}\n', NAME) is None
    assert meson_said('{"name": "other", "result": "OK"}\n', NAME) is None
    assert meson_said("{half written\n", NAME) is None
    assert meson_said(None, NAME) is None and meson_said("", NAME) is None
    # the name in two suites: a line for each
    assert meson_said('{"name": "a:check", "result": "OK"}\n{"name": "b:check", "result": "OK"}\n', NAME) is True
    assert meson_said('{"name": "a:check", "result": "OK"}\n{"name": "b:check", "result": "FAIL"}\n', NAME) is False
    assert meson_said('{"name": "a:check", "result": "OK"}\n{"name": "b:check", "result": "SKIP"}\n', NAME) is True


def test_what_ctest_s_report_says_of_a_test():
    assert ctest_said('<testsuite><testcase name="check" status="run" time="0.01"/></testsuite>', NAME) is True
    assert ctest_said('<testsuite><testcase name="check" status="fail"><failure message="oh no"/></testcase></testsuite>', NAME) is False
    assert ctest_said('<testsuite><testcase name="check" status="notrun"/></testsuite>', NAME) is None
    assert ctest_said('<testsuite><testcase name="check" status="disabled"/></testsuite>', NAME) is None
    assert ctest_said('<testsuite><testcase name="other" status="run"/></testsuite>', NAME) is None
    assert ctest_said("<testsuite><testcase", NAME) is None
    assert ctest_said(None, NAME) is None and ctest_said("", NAME) is None
    both = '<testsuite><testcase name="check" status="run"/><testcase name="check" status="fail"/></testsuite>'
    assert ctest_said(both, NAME) is False
