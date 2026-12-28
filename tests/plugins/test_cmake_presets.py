import json

import pytest

from candide.plugins.cmake_presets import Preset, read_presets, with_own_toolchain


@pytest.mark.parametrize(
    "said",
    [
        "", "[]", "3", '{"configurePresets": 3}', '{"configurePresets": [1, {"hidden": false}, null]}',
        '{"include": "a"}', '{"include": [3, "CMakePresets.json", "nowhere.json"]}',
    ],
)
def test_a_file_that_is_not_as_it_should_be_has_no_presets(tmp_path, said):
    (tmp_path / "CMakePresets.json").write_text(said)
    assert read_presets(tmp_path) == []


def test_presets_that_inherit_from_each_other_in_a_circle(tmp_path):
    said = {
        "configurePresets": [{"name": "c"}],
        "buildPresets": [
            {"name": "a", "inherits": "b"}, {"name": "b", "inherits": "a"}, {"name": "ok", "inherits": ["a", "far"]},
            {"name": "far", "configurePreset": "c"}, {"name": "lost", "configurePreset": "gone"},
        ],
    }
    (tmp_path / "CMakePresets.json").write_text(json.dumps(said))
    assert read_presets(tmp_path) == [Preset("configure", "c", "c"), Preset("build", "ok", "c"), Preset("build", "far", "c")]


def test_a_build_preset_says_all_it_asks_for(tmp_path):
    said = {
        "configurePresets": [{"name": "c"}],
        "buildPresets": [
            {"name": "a", "configurePreset": "c", "targets": "one", "inherits": ["b", "elsewhere"]},
            {"name": "b", "hidden": True, "targets": ["two", 3], "nativeToolOptions": ["-k", "0"]},
        ],
    }
    (tmp_path / "CMakePresets.json").write_text(json.dumps(said))
    assert read_presets(tmp_path)[1].asks == ("one", "two", "3", "-k", "0", "elsewhere")


def test_a_file_outside_the_project_is_not_read(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (tmp_path / "out.json").write_text('{"configurePresets": [{"name": "x"}]}')
    (root / "CMakePresets.json").write_text('{"include": ["../out.json"]}')
    assert read_presets(root) == []


def _asking(folder, *presets):
    (folder / "cmake").mkdir(exist_ok=True)
    (folder / "cmake/arm.cmake").touch()
    (folder / "CMakePresets.json").write_text(json.dumps({"version": 6, "configurePresets": list(presets)}))
    return with_own_toolchain(folder)


def test_the_toolchain_of_a_project_below_may_be_beside_it(tmp_path):
    below = tmp_path / "projects/uart"
    below.mkdir(parents=True)
    said = {"name": "BluePill", "toolchainFile": "${sourceDir}/../../arm.cmake"}
    (tmp_path / "arm.cmake").touch()
    _asking(below, said)
    assert with_own_toolchain(below, tmp_path) == "BluePill"
    assert with_own_toolchain(below) == ""
    assert with_own_toolchain(below, tmp_path / "projects") == ""


def test_the_preset_to_begin_with_brings_the_project_s_own_toolchain(tmp_path):
    """As STM32CubeMX writes them: without it the code for the board was compiled for this computer."""
    hidden = {"name": "default", "hidden": True, "toolchainFile": "${sourceDir}/cmake/arm.cmake"}
    assert _asking(tmp_path, hidden, {"name": "Debug", "inherits": "default"}, {"name": "Release", "inherits": "default"}) == "Debug"
    assert _asking(tmp_path, {"name": "host"}, {"name": "board", "cacheVariables": {"CMAKE_TOOLCHAIN_FILE": "cmake/arm.cmake"}}) == "board"
    typed = {"CMAKE_TOOLCHAIN_FILE": {"type": "FILEPATH", "value": "${sourceDir}/cmake/arm.cmake"}}
    assert _asking(tmp_path, {"name": "typed", "cacheVariables": typed}) == "typed"


@pytest.mark.parametrize("said", [
    {}, {"toolchainFile": "$env{VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake"}, {"toolchainFile": "cmake/missing.cmake"}, {"toolchainFile": "/etc/passwd"},
    {"toolchainFile": "../arm.cmake"}, {"toolchainFile": 3}, {"cacheVariables": ["CMAKE_TOOLCHAIN_FILE"]},
    {"toolchainFile": "cmake/arm.cmake", "condition": {"type": "equals", "lhs": "${hostSystemName}", "rhs": "Windows"}},
])
def test_no_preset_is_begun_with_when_its_toolchain_may_not_be_there(tmp_path, said):
    (tmp_path / "arm.cmake").touch()
    project = tmp_path / "project"
    project.mkdir()
    assert _asking(project, {"name": "a", **said}) == ""
