"""Zephyr: where it is, which projects are built with it, what its commands need, and the boards it has."""

import os

import pytest

from candide.plugins import zephyr
from candide.plugins.zephyr import Known, environment, find
from conftest import write_program

PROGRAMS = "Scripts" if os.name == "nt" else "bin"  # where a Python environment keeps its programs


def make_zephyr(folder):
    (folder / "share" / "zephyr-package" / "cmake").mkdir(parents=True)
    (folder / "share" / "zephyr-package" / "cmake" / "ZephyrConfig.cmake").write_text("")
    return folder


def make_workspace(folder, base="zephyr"):
    (folder / ".west").mkdir(parents=True)
    (folder / ".west" / "config").write_text(f"[manifest]\n  path = {base}\n\n[zephyr]\n  base = {base}\n")
    return folder


def make_sdk(folder, version="zephyr-sdk-1000.1"):
    (folder / version / "cmake").mkdir(parents=True)
    (folder / version / "cmake" / "Zephyr-sdkConfig.cmake").write_text("")
    return folder / version


def make_board(folder, name, full_name, vendor="st"):
    there = folder / vendor / name
    there.mkdir(parents=True)
    (there / "board.yml").write_text(f"board:\n  name: {name}\n  full_name: {full_name}\n  vendor: {vendor}\n  socs:\n    - name: {name}soc\n")
    return there


def test_the_one_of_the_environment_goes_before_the_workspace_then_the_usual_folder(tmp_path):
    home = tmp_path / "home"
    usual = make_zephyr(make_workspace(home / "zephyrproject") / "zephyr")
    workspace = make_workspace(tmp_path / "zephyrproject")
    inside = make_zephyr(workspace / "zephyr")
    own = make_zephyr(tmp_path / "own")
    project = workspace / "applications" / "blink"
    project.mkdir(parents=True)
    assert find(project, {"ZEPHYR_BASE": str(own)}, home) == zephyr.Install(own, None)
    assert find(project, {}, home) == zephyr.Install(inside, None)
    assert find(tmp_path / "elsewhere", {}, home) == zephyr.Install(usual, None)
    assert find(tmp_path / "elsewhere", {}, tmp_path / "nothing") is None


def test_a_variable_that_names_no_zephyr_is_passed_over(tmp_path):
    workspace = make_workspace(tmp_path / "zephyrproject")
    inside = make_zephyr(workspace / "zephyr")
    project = workspace / "applications" / "blink"
    project.mkdir(parents=True)
    assert find(project, {"ZEPHYR_BASE": str(tmp_path / "gone")}, tmp_path / "nothing") == zephyr.Install(inside, None)


def test_the_python_environment_beside_west_gives_the_build_its_programs(tmp_path):
    workspace = make_workspace(tmp_path / "zephyrproject")
    base = make_zephyr(workspace / "zephyr")
    (workspace / ".venv" / PROGRAMS).mkdir(parents=True)
    assert find(tmp_path / "project", {"ZEPHYR_BASE": str(base)}, tmp_path / "nothing") == zephyr.Install(base, workspace / ".venv" / PROGRAMS)
    (workspace / ".venv").rename(workspace / "venv")
    assert find(tmp_path / "project", {"ZEPHYR_BASE": str(base)}, tmp_path / "nothing") == zephyr.Install(base, workspace / "venv" / PROGRAMS)


def test_its_environment_names_zephyr_and_puts_the_programs_first(tmp_path):
    base, programs, empty = make_zephyr(tmp_path / "zephyr"), tmp_path / "zephyrproject" / ".venv" / PROGRAMS, tmp_path / "nothing"
    no_sdk = {"ZEPHYR_SDK_INSTALL_DIR": str(tmp_path / "no-sdk")}
    said = environment(zephyr.Install(base, programs), str(empty), no_sdk, tmp_path)
    assert said == {"ZEPHYR_BASE": str(base), "PATH": os.pathsep.join([str(programs), str(empty)])}
    assert environment(zephyr.Install(base, None), str(empty), no_sdk, tmp_path) == {"ZEPHYR_BASE": str(base), "PATH": str(empty)}


def test_an_arm_gcc_does_for_arm_boards_when_there_is_no_zephyr_sdk(tmp_path):
    toolchain = tmp_path / "toolchain"
    (toolchain / PROGRAMS).mkdir(parents=True)
    write_program(toolchain / PROGRAMS, "arm-none-eabi-gcc", "")
    base, path = make_zephyr(tmp_path / "zephyr"), str(toolchain / PROGRAMS)
    no_sdk = {"ZEPHYR_SDK_INSTALL_DIR": str(tmp_path / "no-sdk")}
    said = environment(zephyr.Install(base, None), path, no_sdk, tmp_path)
    assert (said["ZEPHYR_TOOLCHAIN_VARIANT"], said["GNUARMEMB_TOOLCHAIN_PATH"]) == ("gnuarmemb", str(toolchain))


def test_neither_the_toolchain_nor_a_sdk_is_chosen_for_the_user(tmp_path):
    toolchain = tmp_path / "toolchain"
    (toolchain / PROGRAMS).mkdir(parents=True)
    write_program(toolchain / PROGRAMS, "arm-none-eabi-gcc", "")
    base, path = make_zephyr(tmp_path / "zephyr"), str(toolchain / PROGRAMS)
    sdk = {"ZEPHYR_SDK_INSTALL_DIR": str(make_sdk(tmp_path / "opt"))}
    assert "ZEPHYR_TOOLCHAIN_VARIANT" not in environment(zephyr.Install(base, None), path, sdk, tmp_path)
    chosen = {"ZEPHYR_SDK_INSTALL_DIR": str(tmp_path / "no-sdk"), "ZEPHYR_TOOLCHAIN_VARIANT": "llvm"}
    assert "GNUARMEMB_TOOLCHAIN_PATH" not in environment(zephyr.Install(base, None), path, chosen, tmp_path)


def test_the_newest_sdk_where_cmake_looks_is_the_one(tmp_path):
    for place in ("", ".local/opt", "bin"):
        make_sdk(tmp_path / place, "zephyr-sdk-1000.1")
    newest = make_sdk(tmp_path / ".local/opt", "zephyr-sdk-1000.10")
    assert zephyr.has_sdk({}, tmp_path) == newest
    assert zephyr.has_sdk({"ZEPHYR_SDK_INSTALL_DIR": str(tmp_path / "sdk")}, tmp_path) is None
    assert zephyr.has_sdk({"ZEPHYR_SDK_INSTALL_DIR": str(newest)}, tmp_path) == newest



@pytest.mark.parametrize(
    ("cmake", "known"),
    [
        ("find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})", True),
        ("# an application of Zephyr\nfind_package(Zephyr HINTS $ENV{ZEPHYR_BASE})", True),
        ("  find_package( Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})", True),
        ("# find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})", False),
        ("find_package(ZephyrSomething REQUIRED)", False),
        ("project(blink)", False),
    ],
)
def test_a_project_is_known_by_what_it_asks_for(cmake, known):
    assert zephyr.is_zephyr(cmake) is known


def test_the_board_of_a_folder_is_the_name_before_the_first_slash():
    assert zephyr.board_of("BOARD:STRING=nrf5340dk/nrf5340/cpuapp\nCACHED_BOARD:STRING=rpi_pico/rp2040/w\n") == "rpi_pico"
    assert zephyr.board_of("CACHED_BOARD:STRING=nucleo_f446re\n") == "nucleo_f446re"
    assert zephyr.board_of("CMAKE_BUILD_TYPE:STRING=Debug\n") == ""


def test_a_board_is_named_and_titled_by_its_file(tmp_path):
    make_board(tmp_path / "boards", "nucleo_f446re", "Nucleo F446RE")
    assert zephyr.boards([tmp_path / "boards"]) == [Known("nucleo_f446re", "Nucleo F446RE")]


def test_a_file_that_names_several_boards(tmp_path):
    there = tmp_path / "boards" / "st" / "nucleo"
    there.mkdir(parents=True)
    (there / "board.yml").write_text(
        "boards:\n  - name: nucleo_f446re\n    full_name: Nucleo F446RE\n    vendor: st\n  - name: nucleo_f411re\n    full_name: Nucleo F411RE\n"
    )
    assert [known.name for known in zephyr.boards([tmp_path / "boards"])] == ["nucleo_f411re", "nucleo_f446re"]


def test_a_title_is_read_from_the_file_of_that_board_alone(tmp_path):
    make_board(tmp_path / "boards", "nrf5340dk", "nRF5340 DK", "nordic")
    make_board(tmp_path / "boards" / "st", "nucleo_f446re", "Nucleo F446RE", "nucleo")  # one folder deeper
    folders = [tmp_path / "nowhere", tmp_path / "boards"]
    assert [zephyr.title_of(folders, name) for name in ("nrf5340dk", "nucleo_f446re", "mine")] == ["nRF5340 DK", "Nucleo F446RE", "mine"]


def test_a_workspace_names_nothing_outside_itself(tmp_path):
    other = make_zephyr(tmp_path / "other")
    for base in (str(other), "../other"):
        workspace = make_workspace(tmp_path / f"workspace{len(base)}", base)
        assert zephyr.find(workspace, {}, tmp_path / "home") is None


def test_a_board_one_folder_deeper_is_known_too(tmp_path):
    there = tmp_path / "boards" / "st" / "nucleo" / "nucleo_f446re"
    there.mkdir(parents=True)
    (there / "board.yml").write_text("board:\n  name: nucleo_f446re\n  full_name: Nucleo F446RE\n")
    assert zephyr.boards([tmp_path / "boards"]) == [Known("nucleo_f446re", "Nucleo F446RE")]


def test_a_board_of_several_processors_is_named_by_its_identifier(tmp_path):
    there = make_board(tmp_path / "boards", "nrf5340dk", "nRF5340 DK")
    for processor in ("cpuapp", "cpunet"):
        (there / f"nrf5340dk_nrf5340_{processor}.yaml").write_text(f"identifier: nrf5340dk/nrf5340/{processor}\nname: NRF5340-DK-{processor}\n")
    assert zephyr.boards([tmp_path / "boards"]) == [Known(f"nrf5340dk/nrf5340/{processor}", "nRF5340 DK") for processor in ("cpuapp", "cpunet")]


def test_the_projects_own_boards_are_listed_with_zephyrs(tmp_path):
    make_board(tmp_path / "zephyr" / "boards", "nucleo_f446re", "Nucleo F446RE")
    make_board(tmp_path / "project" / "boards", "my_board", "My Board")
    known = zephyr.boards([tmp_path / "zephyr" / "boards", tmp_path / "project" / "boards"])
    assert [each.name for each in known] == ["my_board", "nucleo_f446re"]


def test_a_file_that_cannot_be_read_or_is_huge_is_skipped(tmp_path):
    boards = tmp_path / "boards"
    make_board(boards, "good", "Good Board")
    unreadable = boards / "st" / "unreadable"
    unreadable.mkdir()
    (unreadable / "board.yml").mkdir()  # a folder where a file should be
    huge = make_board(boards, "huge", "Huge Board")
    (huge / "board.yml").write_text("board:\n  name: huge\n  full_name: Huge Board\ndescription: " + "x" * 200_000 + "\n")
    assert zephyr.boards([boards]) == [Known("good", "Good Board")]


def test_a_folder_that_is_not_there_is_passed_over(tmp_path):
    assert zephyr.boards([tmp_path / "nowhere"]) == []


def test_wests_program_is_the_one_of_the_python_environment(tmp_path):
    program = write_program(tmp_path, "west", "")
    assert zephyr.west(str(tmp_path)) == str(program)
    assert zephyr.west(str(tmp_path / "nowhere")) == "west"
