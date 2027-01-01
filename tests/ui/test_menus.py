"""What each project gets in its menus, and what is grey."""

import pathlib
import re

import pytest

from candide.ui import menus


def _flat(items):
    return [each for item in items for each in (_flat(item["items"]) if item != "-" and "items" in item else [item])]


def _texts(menu, *there):
    return [item if item == "-" else item["text"] for item in _flat(menus.prism_items(menu, {}, there))]


def _enabled(menu, *there):
    return {item["text"]: item["enabled"] for item in _flat(menus.prism_items(menu, {}, there)) if item != "-"}


def test_a_project_without_a_build_has_nothing_to_build():
    assert _texts(menus.BUILD_MENU) == []
    assert "Run Target\u2026" not in _texts(menus.RUN_MENU)
    assert _texts(menus.BUILD_MENU, "builds")[0] == "Build"


def test_an_fpga_project_simulates_and_has_no_build_folder():
    assert _texts(menus.BUILD_MENU, "builds") == ["Build", "-", "Cancel"]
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
        "python.create_environment", "project.update", "window.stop", "mcu.build_for", "image.run",
        "micropython.load", "micropython.install",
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
    assert _enabled(menus.DEBUG_MENU)["Restart"] is False and _enabled(menus.DEBUG_MENU, "debugged")["Restart"] is True
    assert [text for text, on in _enabled(menus.EDIT_MENU).items() if on] == ["Find in Files\u2026", "Replace in Files\u2026"]


def test_no_separator_is_left_alone():
    for there in ((), ("builds",), ("panel.run",)):
        for menu in menus.BAR.values():
            texts = [item if item == "-" else item["text"] for item in menus.prism_items(menu, {}, there)]
            assert "-" not in (texts[:1] + texts[-1:])
            assert all(a != "-" or b != "-" for a, b in zip(texts, texts[1:]))


def test_every_need_is_known():
    known = menus.GREYED | {"", "builds", "build_folders", "build_terminal", "targets", "programs", "checks", "of_c", "find_errors", "wipes", "profiles", "modules", "crates", "boards", "zephyr", "sketch", "examples", "board_debug", "perf", "prism", "simulates", "proofs", "board", "flash", "runs", "no_build", "cube", "presets", "cpp", "latex", "python", "review", "git", "commit_checks", "pull", "diff", "file_diff", "github", "template", "file_changes", "notebook", "script", "cells", "pieces", "kept", "memory", "instructions", "requests"}
    needs = {item.needs for menu in menus.BAR.values() for item in menus.flat(menu)}
    assert {need for need in needs - known if not need.startswith(("panel.", "agent."))} == set()


def test_only_a_library_of_arduino_with_examples_chooses_a_sketch():
    assert "Sketch\u2026" not in _texts(menus.BUILD_MENU, "builds", "sketch")
    assert "Sketch\u2026" in _texts(menus.BUILD_MENU, "builds", "sketch", "examples")
    assert menus.said("arduino.use_sketch") == "Choosing the sketch"


def test_the_instructions_are_offered_only_for_a_debugger_that_shows_them():
    assert "Step Over One Instruction" not in _texts(menus.DEBUG_MENU, "debugging", "memory")
    assert "Step Over One Instruction" in _texts(menus.DEBUG_MENU, "debugging", "instructions")
    assert "Show the Instructions Here" in _texts(menus.DEBUG_MENU, "debugging", "instructions")


def test_what_goes_together_is_one_submenu_unless_the_project_has_one_of_it():
    run = menus.prism_items(menus.RUN_MENU, {}, {"file", "cpp"})
    (profile,) = [item for item in run if item != "-" and item["text"] == "Profile"]
    assert [item["text"] for item in profile["items"]] == ["Time It\u2026", "Profile File", "Profile a Running Program\u2026", "Profile Compile Time"]
    alone = (menus.Group("More", (menus.Item("One", "x.one"), menus.Item("Two", "x.two", needs="cpp"))),)
    assert [item["text"] for item in menus.prism_items(alone, {}, ())] == ["One"]


def test_what_is_shown_is_ticked():
    shown = _flat(menus.prism_items(menus.VIEW_MENU, {}, (), {"window.spelling": True, "window.spaces_shown": False}))
    ticks = {item["text"]: item["checked"] for item in shown if item != "-" and "checked" in item}
    assert ticks == {"Misspelt Words": True, "Spaces and Tabs": False}


def test_no_menu_is_longer_than_a_small_screen():
    everything = {item.needs for menu in menus.BAR.values() for item in menus.flat(menu)}
    for name, menu in menus.BAR.items():
        assert len(menus.prism_items(menu, {}, everything)) <= 34, name


def test_the_manual_and_the_messages_name_the_items_where_they_are():
    """"Run > Profile > Profile File": a path to nowhere sends the reader looking."""
    paths = [menus.path_of(menu, item).rstrip("\u2026") for menu, items in menus.BAR.items() for item in menus.flat(items)]
    groups = [f"{menu.removesuffix('_menu').capitalize()} > {entry.text}" for menu, items in menus.BAR.items() for entry in items if isinstance(entry, menus.Group)]
    root = pathlib.Path(__file__).parents[2]
    files = [*(root / "docs/manual").glob("*.md"), root / "README.md", root / "docs/release-notes/next.md", *(root / "src/candide").rglob("*.py")]
    lost = []
    for file in files:
        text = re.sub(r"\s*\n\s*", " ", file.read_text("utf-8")).replace("\\u2026", "\u2026")
        for said in re.finditer(r"\b(?:File|Edit|View|Go|Build|Run|Debug|Review|Git) > [A-Z][^\"`]{0,80}", text):
            if not said[0].startswith((*paths, *groups)):
                lost.append(f"{file.name}: {said[0]}")
    assert lost == []
