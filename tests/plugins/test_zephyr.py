"""Zephyr: where it is, which projects are built with it, what its commands need, and the boards it has."""

import os
import pathlib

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


LISTED = """\
nucleo_f446re\tNucleo F446RE\tstm32f446xx\tNone\tNone
nrf5340dk\tnRF5340 DK\tnrf5340/cpuapp,nrf5340/cpuapp/ns,nrf5340/cpunet\tNone\tNone
native_sim\tNative simulator - native_sim\tnative,native/64\tNone\tNone
arduino_uno_r4\tArduino UNO R4 Minima/WiFi\tr7fa4m1ab3cfm\tminima,wifi\tminima
"""  # some lines of the real one's, Zephyr 4.5


def test_a_board_is_listed_as_cmake_takes_it_with_its_processors_and_revisions():
    assert [(known.name, known.title) for known in zephyr.boards(LISTED)] == [
        ("arduino_uno_r4", "Arduino UNO R4 Minima/WiFi"),
        ("arduino_uno_r4@wifi", "Arduino UNO R4 Minima/WiFi"),
        ("native_sim", "Native simulator - native_sim"),
        ("native_sim/native/64", "Native simulator - native_sim"),
        ("nrf5340dk/nrf5340/cpuapp", "nRF5340 DK"),
        ("nrf5340dk/nrf5340/cpuapp/ns", "nRF5340 DK"),
        ("nrf5340dk/nrf5340/cpunet", "nRF5340 DK"),
        ("nucleo_f446re", "Nucleo F446RE"),
    ]
    assert all(zephyr.is_board(known.name) for known in zephyr.boards(LISTED))


def test_an_older_zephyr_lists_the_names_alone():
    assert zephyr.boards("nucleo_f446re\nqemu_x86\n") == [Known("nucleo_f446re", "nucleo_f446re"), Known("qemu_x86", "qemu_x86")]


def test_what_is_no_boards_name():
    assert not any(map(zephyr.is_board, ("", "-DX=1", "a b", "a;b", "a/", "$(id)", "a\nb")))


def test_the_projects_own_boards_are_asked_for_too(tmp_path):
    assert [argv[1:3] for argv in zephyr.boards_argvs("west", tmp_path)] == [["boards", "-f"]] * 2
    (tmp_path / "boards").mkdir()
    assert [argv[1:4] for argv in zephyr.boards_argvs("west", tmp_path)] == [["boards", "--board-root", str(tmp_path)]] * 2


def test_a_title_is_read_from_the_file_of_that_board_alone(tmp_path):
    make_board(tmp_path / "boards", "nrf5340dk", "nRF5340 DK", "nordic")
    make_board(tmp_path / "boards" / "st", "nucleo_f446re", "Nucleo F446RE", "nucleo")  # one folder deeper
    several = tmp_path / "boards" / "native" / "native_sim"
    several.mkdir(parents=True)
    (several / "board.yml").write_text("boards:\n- name: other\n  full_name: Another\n- name: native_sim\n  full_name: Native simulator\n  socs:\n  - name: native\n")
    folders = [tmp_path / "nowhere", tmp_path / "boards"]
    names = ("nrf5340dk", "nucleo_f446re", "native_sim", "mine")
    assert [zephyr.title_of(folders, name) for name in names] == ["nRF5340 DK", "Nucleo F446RE", "Native simulator", "mine"]


@pytest.mark.skipif(os.name == "nt", reason="Windows does not say who writes where")
def test_a_workspace_that_anybody_writes_in_is_not_used(tmp_path):
    shared = make_workspace(tmp_path / "shared")
    make_zephyr(shared / "zephyr")
    (shared / "app").mkdir()
    assert zephyr.find(shared / "app", {}, tmp_path / "home") is not None
    shared.chmod(0o777)  # as /tmp: another user can put a workspace there
    assert zephyr.find(shared / "app", {}, tmp_path / "home") is None
    assert str(shared) in zephyr.refusal(shared / "app") and zephyr.refusal(tmp_path / "home") == ""


def test_a_workspace_names_nothing_outside_itself(tmp_path):
    other = make_zephyr(tmp_path / "other")
    for base in (str(other), "../other"):
        workspace = make_workspace(tmp_path / f"workspace{len(base)}", base)
        assert zephyr.find(workspace, {}, tmp_path / "home") is None


def test_wests_program_is_the_one_of_the_python_environment(tmp_path):
    program = write_program(tmp_path, "west", "")
    assert pathlib.Path(zephyr.west(str(tmp_path))) == program  # Windows looks for west.EXE
    assert zephyr.west(str(tmp_path / "nowhere")) == "west"
