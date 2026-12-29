"""Projects with nothing to build at their top, and several folders that Meson or CMake set up: the real programs."""

import json
import os
import shutil
import time

import pytest

from candide.core.core import open_workspace
from candide.core.trust import Trust
from tests_helpers_cmake import LISTS, make_project

SHARED = "inline int shared() { return 1; }\n"
MESON = """project('{0}', 'cpp')
test('{0}', executable('{0}', 'main.cpp', include_directories: '../common'))
"""
MAIN = '#include "shared.hpp"\nint main() { return shared() - 1; }\n'


@pytest.fixture
def opened(tmp_path):
    cores = []

    def open_it():
        Trust().trust(tmp_path)
        cores.append(open_workspace(tmp_path))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


@pytest.fixture
def cmake_project(tmp_path):
    if shutil.which("cmake") is None:
        pytest.skip("needs cmake")
    for name in ("pc", "tests"):
        (tmp_path / name).mkdir()
        make_project(tmp_path / name)
    (tmp_path / "tests/CMakeLists.txt").write_text(LISTS.replace("WITH_X", "WITH_Y"))
    (tmp_path / "common").mkdir()
    (tmp_path / "common/shared.hpp").write_text(SHARED)
    return tmp_path


def test_each_folder_with_a_cmake_project_is_set_up_and_built(opened, cmake_project):
    core = opened()
    run = core.commands.run
    assert run("cmake.setup_choices").sources == ("pc", "tests")
    names = lambda source: [option.name for option in run("cmake.setup_choices", source=source).options]
    assert names("pc") == ["WITH_X", "MODE"] and names("tests") == ["WITH_Y", "MODE"]
    with pytest.raises(ValueError, match="say which folder to set up"):
        run("cmake.setup", name="build")
    assert run("cmake.setup", name="pc/build-debug", source="pc", options=["WITH_X=OFF"]).exit_code == 0
    assert run("cmake.setup", name="build-tests", source="tests").exit_code == 0
    assert run("cmake.folders") == ["build-tests", "pc/build-debug"]
    run("cmake.select", name="pc/build-debug")
    assert run("cmake.build").exit_code == 0
    model = run("cmake.model")
    app = next(target for target in model.targets if target.name == "app")
    assert app.declared == str(cmake_project / "pc/CMakeLists.txt") and str(cmake_project / "pc/main.cpp") in app.sources
    assert [test.path for test in model.tests] == ["pc/CMakeLists.txt"] * 2
    assert run("cmake.test").failed_tests == ("bad (1)",)
    assert run("cmake.outdated") == []
    (cmake_project / "pc/CMakeLists.txt").write_text(LISTS + "# changed\n")
    assert run("cmake.outdated") == ["pc/CMakeLists.txt"]


@pytest.mark.skipif(os.name == "nt", reason="Visual C++ has not these checks")
def test_the_tests_built_with_the_checks_are_of_the_same_folder(opened, cmake_project):
    core = opened()
    core.commands.run("cmake.setup", name="pc/build-debug", source="pc")
    core.commands.run("cmake.find_errors", kind="memory")
    assert "pc/build-memory" in core.commands.run("cmake.folders")


@pytest.mark.skipif(shutil.which("meson") is None, reason="needs meson")
def test_each_folder_with_a_meson_project_is_set_up_and_built(opened, tmp_path):
    for name in ("one", "two"):
        (tmp_path / name / "subprojects").mkdir(parents=True)
        (tmp_path / name / "meson.build").write_text(MESON.format(name))
        (tmp_path / name / "meson_options.txt").write_text(f"option('{name}_x', type: 'boolean', value: true)\n")
        (tmp_path / name / "main.cpp").write_text(MAIN)
    (tmp_path / "two/subprojects/fmt.wrap").write_text("[wrap-file]\ndirectory = fmt\n")
    (tmp_path / "common").mkdir()
    (tmp_path / "common/shared.hpp").write_text(SHARED)
    core = opened()
    run = core.commands.run
    with pytest.raises(ValueError, match="there are"):
        run("meson.setup_choices", source="../elsewhere")
    choices = run("meson.setup_choices", source="two")
    assert choices.sources == ("one", "two") and "two_x" in [option.name for option in choices.options]
    assert run("meson.wraps") == []
    assert run("meson.setup", name="two/builddir", source="two").exit_code == 0
    assert run("meson.folders") == ["two/builddir"] and [wrap.name for wrap in run("meson.wraps")] == ["fmt"]
    assert run("meson.build").exit_code == 0 and run("meson.test").exit_code == 0
    assert [target.name for target in run("meson.model").targets] == ["two"]


def test_the_board_is_that_of_the_folder_that_is_built(opened, cmake_project):
    (cmake_project / "tests/STM32F746NGHX_FLASH.ld").write_text("MEMORY\n{\n  RAM (xrw) : ORIGIN = 0x20000000, LENGTH = 320K\n}\n")
    core = opened()
    run = core.commands.run
    assert core.board.now is None and core.firmware is None
    run("cmake.setup", name="pc/build", source="pc")
    assert core.board.now is None and core.firmware is None
    run("cmake.setup", name="tests/build", source="tests")
    assert (core.board.now.title, core.board.now.build, core.board.now.load) == ("STM32F746NG", "cmake.build", "mcu.load")
    run("cmake.select", name="pc/build")
    assert core.board.now is None and core.firmware is None


def test_the_options_of_a_folder_that_is_no_source_are_not_asked(opened, cmake_project):
    with pytest.raises(ValueError, match="there are"):
        opened().commands.run("cmake.setup_choices", source="../elsewhere")


def test_a_design_with_a_simulator_is_no_cmake_project(opened, cmake_project):
    (cmake_project / "top.vhd").write_text("entity top is end entity;\n")
    assert not [info.name for info in opened().commands.list() if info.name.startswith("cmake.")]


@pytest.mark.parametrize("system, file, broken", [("cmake", "CMakeLists.txt", "find_package(Nope REQUIRED)\n"), ("meson", "meson.build", "dependency('nope')\n")])
def test_what_is_wrong_in_the_build_files_is_a_problem_at_its_line(opened, tmp_path, system, file, broken):
    if shutil.which(system) is None:
        pytest.skip(f"needs {system}")
    texts = {"cmake": "cmake_minimum_required(VERSION 3.20)\nproject(it CXX)\n", "meson": MESON.format("it")}
    build = tmp_path / "pc" / file
    build.parent.mkdir()
    build.write_text(texts[system] + broken)
    (build.parent / "main.cpp").write_text(MAIN)
    (tmp_path / "common").mkdir()
    (tmp_path / "common/shared.hpp").write_text(SHARED)
    core = opened()
    wrong = [(f"pc/{file}", build.read_text().count("\n") - 1)]

    def said():
        return [(fact.location.path, fact.location.range.start.line) for fact in core.facts.all("diagnostic") if fact.source == "configure"]

    assert core.commands.run(f"{system}.setup", name="pc/build", source="pc").exit_code != 0 and said() == wrong
    build.write_text(texts[system])
    assert core.commands.run(f"{system}.setup", name="pc/build", source="pc").exit_code == 0 and said() == []
    time.sleep(1.1)  # ninja compares times
    build.write_text(texts[system] + broken)
    assert core.commands.run(f"{system}.build").exit_code != 0 and said() == wrong
    build.write_text(texts[system])
    assert core.commands.run(f"{system}.reconfigure").exit_code == 0 and said() == []
    assert core.commands.run(f"{system}.wipe_rebuild").exit_code == 0 and said() == []


def test_a_preset_of_a_folder_below_is_set_up_there(opened, cmake_project):
    (cmake_project / "pc/mine.cmake").write_text("set(FROM_MINE yes CACHE STRING \"\")\n")
    (cmake_project / "pc/CMakePresets.json").write_text(json.dumps({
        "version": 6,
        "configurePresets": [{"name": "dev", "binaryDir": "${sourceDir}/build/dev", "toolchainFile": "${sourceDir}/mine.cmake"}],
    }))
    core = opened()
    run = core.commands.run
    choices = run("cmake.setup_choices", source="pc")
    assert choices.presets == ("dev",) and choices.preset == "dev"
    assert run("cmake.setup_choices").presets == () == run("cmake.setup_choices", source="tests").presets
    with pytest.raises(ValueError, match="no configure preset"):
        run("cmake.setup_preset", name="dev", source="tests")
    done = run("cmake.setup_preset", name="dev", source="pc")
    assert done.exit_code == 0 and done.command.startswith("cd pc && ")
    assert core.workspace.active_build.name == "pc/build/dev"
    assert "FROM_MINE:STRING=yes" in (cmake_project / "pc/build/dev/CMakeCache.txt").read_text()
    assert run("cmake.build").exit_code == 0
