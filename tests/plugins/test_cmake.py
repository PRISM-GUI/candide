"""CMake projects, with the real cmake and ctest."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import cmake
from candide.plugins.build_model import BuildModel, Target, Test
from candide.plugins.cmake_model import generator_of, python_of, read_model
from candide.plugins.cmake_test_programs import targets_of_tests
from conftest import PROGRAM
from tests_helpers_cmake import make_project

pytestmark = pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")

@pytest.fixture
def project(tmp_path):
    root = tmp_path / "demo"
    root.mkdir()
    return make_project(root)


@pytest.fixture
def opened(project):
    cores = []

    def open_it():
        cores.append(open_workspace(project))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def test_a_folder_whose_first_set_up_failed_is_set_up_again(opened, project):
    """What CMake leaves then has nothing to build."""
    lists = project / "CMakeLists.txt"
    good = lists.read_text()
    lists.write_text(good + "\nfind_package(NowhereAtAll REQUIRED)\n")
    core = opened()
    assert core.commands.run("cmake.setup", name="c").exit_code != 0
    assert (project / "c" / "CMakeCache.txt").is_file() and core.commands.run("cmake.folders") == [] and core.commands.run("cmake.model") is None
    lists.write_text(good)
    assert core.commands.run("cmake.setup", name="c").exit_code == 0
    assert core.commands.run("cmake.build").exit_code == 0
    lists.write_text(good + "\nfind_package(NowhereAtAll REQUIRED)\n")
    assert core.commands.run("cmake.reconfigure").exit_code != 0
    assert core.workspace.active_build.name == "c"  # it can still be built as it was


def test_a_folder_deleted_while_ctest_is_asked_about_it_does_not_come_back(opened, project, monkeypatch):
    Trust().trust(project)
    core = opened()
    core.commands.run("cmake.setup", name="c")
    asked, plugin = threading.Event(), cmake.CMakePlugin
    list_tests = plugin._list_tests

    def late(self, folder):
        asked.set()
        list_tests(self, folder)
        time.sleep(0.3)
        (folder / "Testing" / "Temporary").mkdir(parents=True, exist_ok=True)  # by its full path, as ctest does

    monkeypatch.setattr(plugin, "_list_tests", late)
    core.commands.run("cmake.select", name="c")
    assert asked.wait(5)
    core.commands.run("cmake.delete_folder", name="c")
    time.sleep(0.6)
    assert not (project / "c").exists()


def _reopened(opened, core):
    core.close()  # one core at a time has the project's facts
    return opened()


def test_a_folder_is_set_up_built_and_tested(opened, project):
    core = opened()
    run = core.commands.run
    assert run("cmake.folders") == [] and run("cmake.model") is None
    result = run("cmake.setup", name="build", options=["WITH_X=OFF"])
    assert result.exit_code == 0, result
    assert run("cmake.folders") == ["build"]
    assert core.workspace.active_build.compile_commands is not None
    model = run("cmake.model")
    assert {target.name: target.type for target in model.targets} == {"app": "executable", "util": "static library"}
    app = next(target for target in model.targets if target.name == "app")
    assert app.declared == str(project / "CMakeLists.txt") and "add_executable(app" in (project / "CMakeLists.txt").read_text().splitlines()[app.line]
    assert app.sources and all(pathlib.Path(source).is_file() for source in app.sources) and app.part == ""
    assert "C++" in [compiler.language for compiler in model.compilers] and all(compiler.version for compiler in model.compilers)
    options = {option.name: option for option in model.options}
    assert options["WITH_X"].value is False and options["WITH_X"].description == "Use X"
    assert options["MODE"].choices == ("fast", "slow")
    assert "Release" in options["CMAKE_BUILD_TYPE"].choices

    assert run("cmake.build").exit_code == 0
    assert run("cmake.tests") == ["good", "bad (1)"]
    assert [(test.path, test.line) for test in run("cmake.model").tests] == [("CMakeLists.txt", 9), ("CMakeLists.txt", 10)]
    good = run("cmake.model").tests[0]
    assert pathlib.Path(good.command[0]).stem == "app" and pathlib.Path(good.folder) == project / "build"
    tested = run("cmake.test")
    assert tested.failed_tests == ("bad (1)",)
    results = {result.name: result for result in run("cmake.model").results}
    assert results["good"].result == "OK" and results["bad (1)"].output == "oh no"
    lines = {fact.data["name"]: fact.location.range.start.line for fact in core.facts.of("CMakeLists.txt", "test")}
    assert lines == {"good": 9, "bad (1)": 10}
    assert run("cmake.test_one", name="bad (1)").failed_tests == ("bad (1)",)  # its name is no regular expression
    assert [result.name for result in run("cmake.model").results] == ["bad (1)"]
    assert run("cmake.test_one", name="good").exit_code == 0


def test_an_option_stays_through_configure_and_wipe(opened):
    run = opened().commands.run
    run("cmake.setup", name="build", buildtype="release")
    assert run("cmake.configure", name="MODE", value="slow").exit_code == 0
    assert run("cmake.wipe_rebuild").exit_code == 0
    options = {option.name: option.value for option in run("cmake.model").options}
    assert options["MODE"] == "slow" and (options.get("CMAKE_BUILD_TYPE") or options["configuration"]) == "Release"


def test_a_compile_error_is_a_problem_at_its_line(opened, project):
    core = opened()
    core.commands.run("cmake.setup", name="build")
    (project / "util.cpp").write_text("int util() { return nope; }\n")
    result = core.commands.run("cmake.build")
    assert result.exit_code != 0 and result.errors == 1
    (fact,) = core.facts.of("util.cpp", "diagnostic")
    assert fact.location.range.start.line == 0


def test_a_folder_set_up_outside_candide_is_asked_at_the_first_build(opened, project):
    import subprocess

    subprocess.run(["cmake", "-S", ".", "-B", "out"], cwd=project, check=True, capture_output=True)
    core = opened()
    assert core.commands.run("cmake.folders") == ["out"]
    assert core.commands.run("cmake.model").targets == ()
    assert core.commands.run("cmake.build").exit_code == 0
    assert "app" in [target.name for target in core.commands.run("cmake.model").targets]


def test_a_project_written_for_an_old_cmake_is_set_up(opened, project):
    lists = project / "CMakeLists.txt"
    lists.write_text(re.sub(r"cmake_minimum_required\s*\(.*?\)", "cmake_minimum_required(VERSION 3.1)", lists.read_text()))
    core = opened()
    assert core.commands.run("cmake.setup", name="build").exit_code == 0
    cache = project / "build" / "CMakeCache.txt"
    cache.write_text(cache.read_text().replace("CMAKE_POLICY_VERSION_MINIMUM:UNINITIALIZED", "SOMETHING:UNINITIALIZED"))
    assert core.commands.run("cmake.reconfigure").exit_code == 0  # a folder made with an older CMake
    assert core.commands.run("cmake.build").exit_code == 0
    lists.write_text(lists.read_text() + "message(FATAL_ERROR no)\n")
    assert core.commands.run("cmake.setup", name="other").exit_code == 1


def test_presets_are_listed_and_set_up(opened, project):
    base = {"name": "base", "hidden": True, "generator": "Ninja", "binaryDir": "${sourceDir}/out/${presetName}"}
    presets = {"version": 6, "configurePresets": [base, {"name": "dev", "inherits": "base"}]}
    (project / "CMakePresets.json").write_text(json.dumps(presets))
    run = opened().commands.run
    assert run("cmake.presets") == ["dev"]
    result = run("cmake.setup_preset", name="dev")
    assert result.exit_code == 0, result
    assert run("cmake.folders") == ["out/dev"] and run("cmake.model").targets


def test_a_build_folder_stays_in_the_project(opened):
    run = opened().commands.run
    for name in (".", "../elsewhere"):
        with pytest.raises(ValueError, match="folder of its own"):
            run("cmake.setup", name=name)


def test_only_a_trusted_folder_runs_ctest_when_it_opens(opened, project):
    core = opened()
    core.commands.run("cmake.setup", name="build")
    listing = project / "build" / ".cmake" / "candide-tests.json"
    listing.unlink(missing_ok=True)
    ran = project / "ran"
    with (project / "build" / "CTestTestfile.cmake").open("a") as file:
        file.write(f'file(WRITE "{ran.as_posix()}" "")\n')
    core = _reopened(opened, core)
    time.sleep(0.5)
    assert not ran.exists() and not listing.exists()
    Trust().trust(project)
    _reopened(opened, core)
    deadline = time.monotonic() + 10
    while not listing.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ran.exists() and listing.exists()


def test_meson_builds_a_project_that_has_both(project):
    (project / "meson.build").write_text("project('demo')\n")
    core = open_workspace(project)
    try:
        names = {info.name for info in core.commands.list()}
        assert "meson.model" in names and "cmake.model" not in names
    finally:
        core.close()


def test_half_written_answers_count_as_empty(tmp_path):
    reply = tmp_path / ".cmake" / "api" / "v1" / "reply"
    reply.mkdir(parents=True)
    (reply / "index-1.json").write_text('{"reply": ')
    (tmp_path / ".cmake" / "candide-results.xml").write_text("<testsuite><testcase")
    model = read_model(tmp_path, tmp_path, lambda path: path.read_text() if path.is_file() else None)
    assert (model.targets, model.tests, model.results, model.options) == ((), (), (), ())


def _options(run):
    return {option.name: option for option in run("cmake.model").options}


@pytest.mark.skipif(os.name == "nt" and shutil.which("ninja") is None, reason="CMake takes Visual Studio there, whatever compiler it is told")
@pytest.mark.skipif(not all(map(shutil.which, ("g++", "gcov"))), reason="needs g++ and gcov")
def test_the_lines_the_tests_run_are_counted(opened, project):
    core = opened()
    run = core.commands.run
    run("cmake.setup", name="build", options=["CMAKE_CXX_COMPILER=g++", "CMAKE_CXX_FLAGS=-DA=1"])
    assert _options(run)["--coverage"].value is False
    assert run("cmake.test").coverage == ""
    assert run("cmake.configure", name="--coverage", value="true").exit_code == 0
    assert _options(run)["--coverage"].value is True and _options(run)["CMAKE_CXX_FLAGS"].value == "-DA=1 --coverage"
    (project / "build" / "compile_commands.json").unlink()  # some generators make none
    assert run("cmake.test").coverage.endswith("% of the lines run")
    (fact,) = core.facts.of("util.cpp", "coverage")
    assert fact.data["missed"] == []
    assert run("cmake.wipe_rebuild").exit_code == 0 and _options(run)["--coverage"].value is True
    run("cmake.configure", name="--coverage", value="false")
    assert _options(run)["CMAKE_CXX_FLAGS"].value == "-DA=1"


def test_the_tests_run_what_the_files_say_now(opened, project):
    run = opened().commands.run
    run("cmake.setup", name="build")
    assert run("cmake.test_one", name="good").exit_code == 0  # nothing was built before
    time.sleep(0.05)
    (project / "util.cpp").write_text("int util() { return 5; }\n")
    assert run("cmake.test_one", name="good").failed_tests == ("good",)
    (project / "util.cpp").write_text("int util() { return nope; }\n")
    broken = run("cmake.test")
    assert broken.exit_code != 0 and broken.errors == 1 and broken.failed_tests == ()


@pytest.mark.skipif(shutil.which("ninja") is None, reason="needs ninja")
def test_one_of_several_configurations_is_chosen_and_kept(opened, project):
    (project / "CMakeLists.txt").write_text(
        (project / "CMakeLists.txt").read_text()
        + 'add_test(NAME which COMMAND ${CMAKE_COMMAND} -E echo "built $<CONFIG>")\n'
        + "add_test(NAME slow COMMAND app CONFIGURATIONS Release)\n"
    )
    presets = {"version": 6, "configurePresets": [{"name": "all", "generator": "Ninja Multi-Config", "binaryDir": "${sourceDir}/build"}]}
    (project / "CMakePresets.json").write_text(json.dumps(presets))
    core = opened()
    run = core.commands.run
    run("cmake.setup_preset", name="all")
    option = _options(run)["configuration"]
    assert option.value == "Debug" and "Release" in option.choices
    assert run("cmake.build").exit_code == 0 and (project / "build" / "Debug" / f"app{PROGRAM}").exists()
    assert "slow" not in run("cmake.tests")
    run("cmake.configure", name="configuration", value="Release")
    assert _options(run)["configuration"].value == "Release" and "slow" in run("cmake.tests")
    assert all("Release" in name for target in run("cmake.model").targets for name in target.filenames)
    assert run("cmake.test_one", name="slow").exit_code == 0 and (project / "build" / "Release" / f"app{PROGRAM}").exists()
    with pytest.raises(ValueError, match="no configuration"):
        run("cmake.configure", name="configuration", value="Fast")
    core = _reopened(opened, core)
    assert _options(core.commands.run)["configuration"].value == "Release"


def test_the_build_type_asked_for_is_the_configuration_where_the_generator_makes_several(opened, monkeypatch):
    """Visual Studio's does, and takes no CMAKE_BUILD_TYPE."""
    monkeypatch.setattr("candide.plugins.cmake.ninja", lambda: ["-G", "Ninja Multi-Config"])
    run = opened().commands.run
    run("cmake.setup", name="build", buildtype="release")
    assert _options(run)["configuration"].value == "Release"
    assert run("cmake.configure", name="MODE", value="slow").exit_code == 0 and run("cmake.wipe_rebuild").exit_code == 0
    assert _options(run)["configuration"].value == "Release"
    run("cmake.setup", name="other", buildtype="debug")
    assert _options(run)["configuration"].value == "Debug"


def test_what_made_the_files_of_a_folder_is_read_in_the_cache():
    said = "CMAKE_GENERATOR:INTERNAL={0}\nCMAKE_GENERATOR_INSTANCE:INTERNAL=C:/VS\nCMAKE_GENERATOR_PLATFORM:INTERNAL={1}\nCMAKE_GENERATOR_TOOLSET:INTERNAL=\n"
    assert generator_of(said.format("Visual Studio 18 2026", "x64")) == ["-G", "Visual Studio 18 2026", "-A", "x64"]
    assert generator_of("CMAKE_MAKE_PROGRAM:FILEPATH=/opt/ninja\n" + said.format("Ninja", "")) == ["-G", "Ninja", "-DCMAKE_MAKE_PROGRAM=/opt/ninja"]
    assert generator_of(None) == []


def test_build_and_test_presets_use_the_folder_of_their_configure_preset(opened, project):
    presets = {
        "version": 6,
        "include": ["more/presets.json"],
        "configurePresets": [{"name": "dev", "generator": "Ninja", "binaryDir": "${sourceDir}/out/dev"}],
    }
    more = {
        "version": 6,
        "configurePresets": [{"name": "other", "generator": "Ninja", "binaryDir": "${sourceDir}/out/other"}],
        "buildPresets": [
            {"name": "base", "hidden": True, "configurePreset": "other"},
            {"name": "lib", "inherits": ["base"], "targets": ["util"]},
        ],
        "testPresets": [{"name": "quick", "configurePreset": "other", "filter": {"include": {"name": "good"}}}],
    }
    (project / "more").mkdir()
    (project / "CMakePresets.json").write_text(json.dumps(presets))
    (project / "more" / "presets.json").write_text(json.dumps(more))
    core = opened()
    run = core.commands.run
    assert run("cmake.presets") == ["dev", "other"]
    assert (run("cmake.presets", kind="build"), run("cmake.presets", kind="test")) == (["lib"], ["quick"])
    run("cmake.setup_preset", name="dev")
    built = run("cmake.build_preset", name="lib")
    assert built.exit_code == 0 and core.workspace.active_build.name == "out/other"
    assert not (project / "out" / "other" / f"app{PROGRAM}").exists()
    tested = run("cmake.test_preset", name="quick")
    assert tested.exit_code == 0 and [result.name for result in run("cmake.model").results] == ["good"]
    with pytest.raises(ValueError, match="no build preset"):
        run("cmake.build_preset", name="quick")


def _with_a_workflow(project, tests):
    file = project / "CMakeLists.txt"
    file.write_text(file.read_text() + "set(CPACK_GENERATOR TGZ)\nset(CPACK_PACKAGE_FILE_NAME all-1)\ninclude(CPack)\ninstall(TARGETS app)\n")
    steps = [("configure", "dev"), ("build", "app"), ("test", tests), ("package", "archive")]
    (project / "CMakePresets.json").write_text(json.dumps({
        "version": 6,
        "configurePresets": [{"name": "dev", "generator": "Ninja", "binaryDir": "${sourceDir}/out"}],
        "buildPresets": [{"name": "app", "configurePreset": "dev"}],
        "testPresets": [{"name": "all", "configurePreset": "dev"},
                        {"name": "good", "configurePreset": "dev", "filter": {"include": {"name": "good"}}}],
        "packagePresets": [{"name": "archive", "configurePreset": "dev", "generators": ["TGZ"]}],
        "workflowPresets": [{"name": "release", "steps": [{"type": kind, "name": name} for kind, name in steps]}],
    }))


def test_a_package_preset_and_all_the_steps_of_a_workflow(opened, project):
    _with_a_workflow(project, "good")
    run = opened().commands.run
    assert (run("cmake.presets", kind="package"), run("cmake.presets", kind="workflow")) == (["archive"], ["release"])
    whole = run("cmake.workflow_preset", name="release")
    assert whole.exit_code == 0 and whole.note == "all-1.tar.gz", whole
    assert [result.name for result in run("cmake.model").results] == ["good"]
    assert run("cmake.package_preset", name="archive").note == "all-1.tar.gz"


def test_a_workflow_ends_at_the_step_that_fails(opened, project):
    _with_a_workflow(project, "all")
    failed = opened().commands.run("cmake.workflow_preset", name="release")
    assert failed.exit_code != 0 and failed.note == "" and not list(project.rglob("all-1.tar.gz"))


def test_a_failed_test_points_at_the_line_that_failed(opened, project):
    (project / "check.cpp").write_text('#include <cstdio>\nint main() { std::printf("%s:2: ERROR: CHECK( 1 == 2 ) is NOT correct!\\n", __FILE__); return 1; }\n')
    with (project / "CMakeLists.txt").open("a") as file:
        file.write("add_executable(check check.cpp)\nadd_test(NAME checks COMMAND check)\n")
    core = opened()
    core.commands.run("cmake.setup", name="build")
    core.commands.run("cmake.build")
    core.commands.run("cmake.test")
    (fact,) = core.facts.of("check.cpp", "test")
    assert (fact.data["name"], fact.message, fact.location.range.start.line) == ("checks", "FAIL", 1)
    core.commands.run("cmake.test_one", name="good")
    assert core.facts.of("check.cpp", "test") == []


LOADS = """
foreach(name flash erase-flash)
  add_custom_target(${name} COMMAND "${CMAKE_COMMAND}" -E touch "${CMAKE_SOURCE_DIR}/ran-${name}")
endforeach()
"""


@pytest.fixture
def with_loads(project):
    (project / "CMakeLists.txt").write_text((project / "CMakeLists.txt").read_text() + LOADS)
    return project


def _ran(project):
    return sorted(path.name for path in project.glob("ran-*"))


def test_an_agent_builds_programs_and_libraries_only(opened, with_loads, as_agent):
    core = opened()
    core.commands.run("cmake.setup", name="build")
    for target in ("flash", "erase-flash", "nowhere", "--clean-first"):
        with pytest.raises(ValueError, match=f"{target}: not a program or a library.*mcu.load"):
            as_agent(core, "cmake.build_target", target=target)
    assert _ran(with_loads) == []
    assert as_agent(core, "cmake.build_target", target="app").exit_code == 0 and list((with_loads / "build").glob("app*"))
    assert as_agent(core, "cmake.build").exit_code == 0 and _ran(with_loads) == []
    assert core.commands.run("cmake.build_target", target="flash").exit_code == 0 and _ran(with_loads) == ["ran-flash"]  # the user's click


def test_an_agent_builds_in_a_folder_set_up_outside_candide(opened, with_loads, as_agent):
    subprocess.run(["cmake", "-S", with_loads, "-B", with_loads / "build"], check=True, capture_output=True)
    core = opened()
    with pytest.raises(ValueError, match="mcu.load"):
        as_agent(core, "cmake.build_target", target="flash")
    assert as_agent(core, "cmake.build_target", target="app").exit_code == 0 and _ran(with_loads) == []


@pytest.mark.skipif(shutil.which("ninja") is None, reason="needs ninja")
def test_an_agents_build_preset_loads_nothing_either(opened, with_loads, as_agent):
    builds = {
        "lib": {"targets": "util"}, "load": {"targets": ["app", "flash"]}, "above": {"inherits": "load"},
        "hidden": {"nativeToolOptions": ["flash"]}, "whole": {},
    }
    presets = {
        "version": 6,
        "configurePresets": [{"name": "dev", "generator": "Ninja", "binaryDir": "${sourceDir}/build"}],
        "buildPresets": [{"name": name, "configurePreset": "dev", **said} for name, said in builds.items()],
    }
    (with_loads / "CMakePresets.json").write_text(json.dumps(presets))
    core = opened()
    for name in ("load", "above", "hidden"):
        with pytest.raises(ValueError, match="flash: not a program or a library"):
            as_agent(core, "cmake.build_preset", name=name)
    assert [as_agent(core, "cmake.build_preset", name=name).exit_code for name in ("lib", "whole")] == [0, 0]
    assert _ran(with_loads) == []
    assert core.commands.run("cmake.build_preset", name="hidden").exit_code == 0 and _ran(with_loads) == ["ran-flash"]


def test_the_build_files_changed_since_the_folder_was_made_are_told(opened, project):
    run = opened().commands.run
    run("cmake.setup", name="build")
    assert run("cmake.outdated") == []
    file = project / "CMakeLists.txt"
    file.write_text(file.read_text() + "message(FATAL_ERROR no)\n")
    assert run("cmake.outdated") == ["CMakeLists.txt"]
    assert run("cmake.reconfigure").exit_code != 0
    assert run("cmake.outdated") == ["CMakeLists.txt"]
    file.write_text(file.read_text().replace("FATAL_ERROR no", "STATUS yes"))
    assert run("cmake.reconfigure").exit_code == 0
    assert run("cmake.outdated") == []


def _model(*tests):
    targets = (Target("t1", "executable", "1", ("tests/t1",)), Target("t2", "executable", "2", ("/elsewhere/t2",)), Target("lib", "shared library", "3", ("lib.so",)))
    return BuildModel(pathlib.Path("/p/b"), targets=targets, tests=tests)


def _nothing(_path):
    return None


def test_what_a_test_runs_is_enough_to_build():
    one, two = Test("one", command=("/p/b/tests/t1", "--x")), Test("two (1)", command=("/elsewhere/t2",))
    assert targets_of_tests(_model(one, two), ["one"], _nothing) == ["t1"]
    assert targets_of_tests(_model(one, two), ["one", "two (1)"], _nothing) == ["t1", "t2"]


def test_the_program_may_be_started_by_another():
    wrapped = Test("w", command=("/usr/bin/sh", "/p/out.sh", "./t1"), folder="/p/b/tests")
    elsewhere = Test("e", command=("mpirun", "-n", "2", "./t1"), folder="/p/b")
    assert targets_of_tests(_model(wrapped), ["w"], _nothing) == ["t1"]
    assert targets_of_tests(_model(elsewhere, wrapped), ["w", "e"], _nothing) == []
    files = {"/p/b/CTestTestfile.cmake": 'add_test([=[w]=] "sh" "/p/out.sh" "./t1")\n'}
    assert targets_of_tests(_model(Test("w", folder="/p/b/tests")), ["w"], lambda path: files.get(path.as_posix())) == ["t1"]


def test_a_test_that_may_need_more_builds_everything():
    others = [Test("py", command=("/usr/bin/python3", "x.py")), Test("fixed", command=("/p/b/tests/t1",), brings_others=True), Test("unknown")]
    for test in others:
        assert targets_of_tests(_model(test, Test("one", command=("/p/b/tests/t1",))), [test.name, "one"], _nothing) == []
    assert targets_of_tests(_model(), ["gone"], _nothing) == []


def test_the_program_of_a_test_never_built_is_read_from_what_cmake_wrote():
    files = {
        "/p/b/CTestTestfile.cmake": 'subdirs("tests")\nsubdirs("../../etc")\nsubdirs("/etc")\n',
        "/p/b/tests/CTestTestfile.cmake": 'add_test([=[a (1)]=] "/p/b/tests/t1" "--x")\nset_tests_properties([=[a (1)]=] PROPERTIES A "b")\nadd_test(old "/elsewhere/t2")\nadd_test(py "/usr/bin/python3" "x")\nsubdirs("../tests")\n',
    }
    asked = []

    def read(path):
        asked.append(path.as_posix())
        return files.get(path.as_posix())

    model = _model(Test("a (1)"), Test("old"), Test("py"))
    assert targets_of_tests(model, ["a (1)", "old"], read) == ["t1", "t2"]
    assert targets_of_tests(model, ["py"], read) == []
    assert set(asked) == set(files)


def test_running_one_test_builds_only_its_program(opened, project):
    core = opened()
    run = core.commands.run
    run("cmake.setup", name="build")
    file = project / "CMakeLists.txt"
    file.write_text(file.read_text() + "add_executable(broken broken.cpp)\n")
    (project / "broken.cpp").write_text("no\n")
    assert run("cmake.build").exit_code != 0
    result = run("cmake.test_one", name="good")
    assert result.exit_code == 0 and not result.failed_tests, result
    assert run("cmake.test").exit_code != 0  # all of them need all of it


def test_make_is_told_how_many(opened, project, monkeypatch):
    core = opened()
    (project / "b").mkdir()
    plugin = core.commands._commands["cmake.build"].function.__self__
    monkeypatch.setattr(cmake.machine, "processors", lambda: 7)
    assert plugin._build_argv(project / "b", [])[-2:] == ["--parallel", "7"]
    (project / "b" / "build.ninja").touch()
    assert "--parallel" not in plugin._build_argv(project / "b", [])


@pytest.mark.skipif(sys.platform == "win32", reason="an environment's folders are named otherwise")
def test_the_project_s_environment_takes_the_place_of_the_python_found_first(opened, project, monkeypatch):
    monkeypatch.setenv("Python3_ROOT_DIR", sys.base_prefix)  # CMake prefers it to the active environment
    Trust().trust(project)
    file = project / "CMakeLists.txt"
    run = opened().commands.run
    run("cmake.setup", name="build")
    assert run("cmake.python") == ""
    file.write_text(file.read_text() + "find_package(Python3 REQUIRED COMPONENTS Interpreter)\n")
    run("cmake.reconfigure")
    first = run("cmake.python")
    assert first and str(project) not in first
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", project / ".venv"], check=True)
    run("cmake.reconfigure")
    assert run("cmake.python") == first  # CMake keeps it
    assert run("cmake.use_environment").exit_code == 0
    assert pathlib.Path(run("cmake.python")).parent == project / ".venv/bin"
    run("cmake.wipe_rebuild")
    assert pathlib.Path(run("cmake.python")).parent == project / ".venv/bin"


@pytest.mark.skipif(sys.platform == "win32", reason="an environment's folders are named otherwise")
def test_a_python_package_finds_what_its_environment_has(opened, project):
    """As scikit-build-core's own example with pybind11."""
    Trust().trust(project)
    (project / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.15...4.0)\nproject(${SKBUILD_PROJECT_NAME} VERSION ${SKBUILD_PROJECT_VERSION} LANGUAGES C)\n"
        'find_package(pybindy CONFIG REQUIRED)\nmessage(STATUS "${PROJECT_NAME} ${PROJECT_VERSION} ${pybindy_there}")\n'
    )
    (project / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["scikit-build-core", "pybindy"]\nbuild-backend = "scikit_build_core.build"\n[project]\nname = "my-pkg"\nversion = "1.2.0"\n'
    )
    core = opened()
    assert core.commands.run("cmake.setup", name="build").exit_code != 0
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", project / ".venv"], check=True)
    files = next((project / ".venv/lib").glob("python*/site-packages")) / "pybindy/share/cmake/pybindy"
    files.mkdir(parents=True)
    (files / "pybindyConfig.cmake").write_text("set(pybindy_there yes)\n")
    assert core.commands.run("cmake.setup", name="build").exit_code == 0
    assert "-- my_pkg 1.2.0 yes" in core.output.last("build")[1]


# As FindPythonInterp, which old projects and an old pybind11 use, once it looks for python3.15 before python: another than the environment's.
OLD_FINDER = 'find_program(PYTHON_EXECUTABLE NAMES candide-python3.99 python3)\nif(NOT PYTHON_EXECUTABLE MATCHES "venv")\n  message(FATAL_ERROR "no distutils")\nendif()\n'


@pytest.mark.skipif(sys.platform == "win32", reason="an environment's folders are named otherwise")
def test_a_project_that_finds_python_the_old_way_is_given_the_environment_s(opened, project, tmp_path, monkeypatch):
    Trust().trust(project)
    bin = tmp_path / "newer"
    bin.mkdir()
    (bin / "candide-python3.99").symlink_to(sys.executable)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    file = project / "CMakeLists.txt"
    before = file.read_text()
    run = opened().commands.run
    run("cmake.setup", name="build")
    file.write_text(before + OLD_FINDER)
    assert run("cmake.reconfigure").exit_code != 0 and "candide-python3.99" in run("cmake.python")
    assert run("cmake.setup", name="other").exit_code != 0
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", project / ".venv"], check=True)
    assert run("cmake.use_environment").exit_code == 0
    assert pathlib.Path(run("cmake.python")).parent == project / ".venv/bin"
    assert run("cmake.setup", name="other").exit_code == 0  # the folder that could not be set up


def test_the_python_of_a_build_is_read_in_the_cache():
    assert python_of(None) == python_of("A:STRING=x\n_Python_EXECUTABLE:INTERNAL=\n") == python_of("PYTHON_EXECUTABLE:FILEPATH=PYTHON_EXECUTABLE-NOTFOUND\n") == ""
    assert python_of("PYTHON_EXECUTABLE:FILEPATH=/old/python\n_Python3_EXECUTABLE:INTERNAL=/usr/bin/python3\n") == "/usr/bin/python3"
    assert python_of("X_PYTHON_EXECUTABLE:FILEPATH=/no\nPYTHON_EXECUTABLE:FILEPATH=/old/python\n") == "/old/python"


def test_a_build_says_the_module_its_script_lacked(opened, project):
    run = opened().commands.run
    (project / "make.py").write_text("import surely_not_there\n")
    file = project / "CMakeLists.txt"
    file.write_text(file.read_text() + f'add_custom_target(data ALL COMMAND "{pathlib.Path(sys.executable).as_posix()}" ${{CMAKE_SOURCE_DIR}}/make.py)\n')
    run("cmake.setup", name="build")
    result = run("cmake.build")
    assert result.not_found == ("surely_not_there",) and "not installed: surely_not_there" in str(result)


def test_a_library_kept_in_the_project_is_told_from_its_own_parts(opened, project):
    lists = project / "CMakeLists.txt"
    lists.write_text(lists.read_text() + "find_package(Threads REQUIRED)\nadd_subdirectory(third_party/tiny)\nadd_subdirectory(tests)\n")
    for folder, name in (("third_party/tiny", "tiny"), ("tests", "checks")):
        (project / folder).mkdir(parents=True)
        (project / folder / "a.cpp").write_text("int main() { return 0; }\n")
        (project / folder / "CMakeLists.txt").write_text(f'project({name})\noption({name.upper()}_X "x" OFF)\nadd_executable({name} a.cpp)\n')
    run = opened().commands.run
    assert run("cmake.setup", name="build").exit_code == 0
    model = run("cmake.model")
    assert {target.name: target.part for target in model.targets} == {"app": "", "util": "", "checks": "", "tiny": "tiny"}
    assert ("Threads", "cmake") in [(library.name, library.found_by) for library in model.libraries]
    assert [option.name for option in run("cmake.setup_choices").options] == ["WITH_X", "MODE", "CHECKS_X"]


def test_a_test_runs_again_until_it_fails(opened, project):
    counting = "n = int(open('n.txt').read()) if __import__('os').path.exists('n.txt') else 0\nopen('n.txt', 'w').write(str(n + 1))\nraise SystemExit(n % 4 == 3)\n"
    (project / "flaky.py").write_text(counting, encoding="utf-8")
    with (project / "CMakeLists.txt").open("a", encoding="utf-8") as file:
        file.write(f'\nadd_test(NAME flaky COMMAND "{pathlib.Path(sys.executable).as_posix()}" flaky.py WORKING_DIRECTORY ${{CMAKE_SOURCE_DIR}})\n')
    run = opened().commands.run
    run("cmake.setup", name="build")
    result = run("cmake.test", names=["flaky"], repeat=50)
    assert (result.runs, result.failed_tests, (project / "n.txt").read_text()) == (4, ("flaky",), "4")
    assert (result := run("cmake.test", names=["flaky"], repeat=3)).runs == 3 and result.exit_code == 0


def test_a_project_below_is_set_up_from_its_own_folder(tmp_path):
    """As ESP-IDF's, whose component manager is a module of Python: a folder `json` at the top was taken for Python's."""
    (tmp_path / "json").mkdir()
    (tmp_path / "json" / "__init__.py").touch()
    below = tmp_path / "catch2/host_test"
    below.mkdir(parents=True)
    asks = 'import json; json.dumps(1)'
    (below / "CMakeLists.txt").write_text(f'cmake_minimum_required(VERSION 3.20)\nproject(a NONE)\nexecute_process(COMMAND "{pathlib.Path(sys.executable).as_posix()}" -c "{asks}" RESULT_VARIABLE r)\nif(r)\n  message(FATAL_ERROR "no json")\nendif()\n')
    core = open_workspace(tmp_path)
    try:
        done = core.commands.run("cmake.setup", name="catch2/host_test/build-debug")
        assert done.exit_code == 0 and done.command.startswith("cd catch2/host_test && ") and " -S . -B build-debug " in done.command
        assert (below / "build-debug/CMakeCache.txt").is_file() and core.workspace.active_build.name == "catch2/host_test/build-debug"
        assert core.commands.run("cmake.reconfigure").exit_code == 0
        outside = core.commands.run("cmake.setup", name="build-other")
        assert outside.exit_code == 0 and (tmp_path / "build-other/CMakeCache.txt").is_file()
    finally:
        core.close()
