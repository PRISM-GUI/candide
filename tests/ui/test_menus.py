"""What each project gets in its menus, and what is grey."""

import pytest

from candide.ui import menus


def _texts(menu, *there):
    return [item if item == "-" else item["text"] for item in menus.prism_items(menu, {}, there)]


def _enabled(menu, *there):
    return {item["text"]: item["enabled"] for item in menus.prism_items(menu, {}, there) if item != "-"}


def test_a_project_without_a_build_has_nothing_to_build():
    assert _texts(menus.BUILD_MENU) == []
    assert "Run Target\u2026" not in _texts(menus.RUN_MENU)
    assert _texts(menus.BUILD_MENU, "builds")[0] == "Build"


def test_an_fpga_project_simulates_and_has_no_build_folder():
    assert _texts(menus.BUILD_MENU, "builds") == ["Build", "Cancel"]
    assert "Simulate" in _texts(menus.RUN_MENU, "builds", "simulates")
    assert "Simulate" not in _texts(menus.RUN_MENU, "builds", "build_folders")
    assert menus.said("fpga.simulate") == "Simulate"


def test_only_an_fpga_has_a_flash_of_its_own_to_write():
    assert "Load into the Board" in _texts(menus.BUILD_MENU, "builds", "board")
    assert "Write to Flash\u2026" not in _texts(menus.BUILD_MENU, "builds", "board")
    assert "Write to Flash\u2026" in _texts(menus.BUILD_MENU, "builds", "board", "flash")
    assert menus.said("mcu.load") == menus.said("fpga.load") == "Load into the Board"


def test_only_linux_profiles_a_target():
    assert "Profile Target\u2026" in _texts(menus.RUN_MENU, "build_folders", "perf")
    assert "Profile Target\u2026" not in _texts(menus.RUN_MENU, "build_folders")
    assert menus.said("run.profile_file") == "Profiling a file"


def test_the_words_of_a_cmake_command_are_the_menus():
    assert menus.said("cmake.wipe_rebuild") == menus.said("meson.wipe_rebuild") == "Wipe and Rebuild"
    assert menus.said("cmake.test") == menus.said("meson.test") == "Run All Tests"
    assert menus.said("cmake.setup_preset") == "Setting up the preset" and menus.said("cmake.other") == "cmake.other"


@pytest.mark.parametrize(
    "command",
    [
        "run.file", "run.target", "run.again", "debug.file", "debug.target", "debug.test", "debug.install_adapter", "debug.continue",
        "tests.run", "tests.run_failed", "tests.find", "tests.stop", "language.install_server", "language.choose_server",
        "language.update_servers", "meson.setup", "meson.configure", "meson.select", "cmake.build_preset", "meson.build_target",
        "python.create_environment", "project.update", "window.stop",
    ],
)
def test_what_the_window_runs_has_words(command):
    assert menus.said(command) != command


def test_c_and_cpp_projects_alone_switch_to_a_header():
    assert "Switch Header/Source" not in _texts(menus.GO_MENU)
    assert "Switch Header/Source" in _texts(menus.GO_MENU, "cpp")


def test_what_waits_for_a_file_or_a_debugger_is_grey_not_gone():
    assert _enabled(menus.DEBUG_MENU)["Step Over"] is False
    assert _enabled(menus.DEBUG_MENU, "debugging")["Step Over"] is True
    assert not any(_enabled(menus.EDIT_MENU).values())


def test_no_separator_is_left_alone():
    for there in ((), ("builds",), ("panel.run",)):
        for menu in menus.BAR.values():
            texts = _texts(menu, *there)
            assert "-" not in (texts[:1] + texts[-1:])
            assert all(a != "-" or b != "-" for a, b in zip(texts, texts[1:]))


def test_every_need_is_known():
    known = menus.GREYED | {"", "builds", "build_folders", "targets", "programs", "checks", "of_c", "wipes", "profiles", "modules", "boards", "sketch", "board_debug", "perf", "simulates", "proofs", "board", "flash", "runs", "no_build", "presets", "cpp", "latex", "python", "review", "git", "pull", "diff", "file_diff", "github", "template", "file_changes", "notebook", "script", "cells", "pieces", "kept", "memory"}
    needs = {item.needs for menu in menus.BAR.values() for item in menu if item != "-"}
    assert {need for need in needs - known if not need.startswith("panel.")} == set()
