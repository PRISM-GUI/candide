"""CMake projects, with the real cmake and ctest."""

import json
import shutil
import time

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.cmake_model import read_model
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
    options = {option.name: option for option in model.options}
    assert options["WITH_X"].value is False and options["WITH_X"].description == "Use X"
    assert options["MODE"].choices == ("fast", "slow")
    assert "Release" in options["CMAKE_BUILD_TYPE"].choices

    assert run("cmake.build").exit_code == 0
    assert run("cmake.tests") == ["good", "bad (1)"]
    assert [(test.path, test.line) for test in run("cmake.model").tests] == [("CMakeLists.txt", 9), ("CMakeLists.txt", 10)]
    tested = run("cmake.test")
    assert tested.failed_tests == ("bad (1)",)
    results = {result.name: result for result in run("cmake.model").results}
    assert results["good"].result == "OK" and results["bad (1)"].output == "oh no"
    assert run("cmake.test_one", name="bad (1)").failed_tests == ("bad (1)",)  # its name is no regular expression
    assert [result.name for result in run("cmake.model").results] == ["bad (1)"]
    assert run("cmake.test_one", name="good").exit_code == 0


def test_an_option_stays_through_configure_and_wipe(opened):
    run = opened().commands.run
    run("cmake.setup", name="build", buildtype="release")
    assert run("cmake.configure", name="MODE", value="slow").exit_code == 0
    assert run("cmake.wipe_rebuild").exit_code == 0
    options = {option.name: option.value for option in run("cmake.model").options}
    assert options["MODE"] == "slow" and options["CMAKE_BUILD_TYPE"] == "Release"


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
