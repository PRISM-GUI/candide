"""The Pico SDK: where it is, which projects are built with it and for which board."""

import pytest

from candide.plugins import pico_sdk


def make_sdk(folder, usb=True):
    folder.mkdir(parents=True)
    (folder / "pico_sdk_init.cmake").write_text("")
    if usb:
        (folder / "lib" / "tinyusb" / "src").mkdir(parents=True)
        (folder / "lib" / "tinyusb" / "src" / "tusb.h").write_text("")
    return folder


def test_the_one_of_the_environment_goes_before_the_usual_places(tmp_path):
    usual, own = make_sdk(tmp_path / "home" / "pico" / "pico-sdk"), make_sdk(tmp_path / "own")
    assert pico_sdk.find({"PICO_SDK_PATH": str(own)}, tmp_path / "home") == own
    assert pico_sdk.find({"PICO_SDK_PATH": str(tmp_path / "gone")}, tmp_path / "home") == usual


def test_the_latest_of_the_visual_studio_code_extension_is_found(tmp_path):
    for version in ("2.1.1", "2.10.0", "2.3.1"):
        make_sdk(tmp_path / ".pico-sdk" / "sdk" / version)
    assert pico_sdk.find({}, tmp_path).name == "2.10.0"
    assert pico_sdk.find({}, tmp_path / "nothing") is None


def test_a_program_of_the_computer_that_reads_the_sdk_is_told_where_it_is(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE"):  # Windows' one
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.delenv("PICO_SDK_PATH", raising=False)
    cmake = 'if (NOT PICO_SDK_PATH)\n  message(FATAL_ERROR "PICO_SDK_PATH is not defined")'
    assert pico_sdk.environment_for(cmake) == {} and pico_sdk.lacks("PICO_SDK_PATH is not defined")
    sdk = make_sdk(tmp_path / "pico" / "pico-sdk")
    assert pico_sdk.environment_for(cmake) == {"PICO_SDK_PATH": str(sdk)} and not pico_sdk.lacks("PICO_SDK_PATH is not defined")
    assert pico_sdk.environment_for("project(x)") == {}


def test_an_sdk_cloned_without_its_parts_has_no_usb(tmp_path):
    assert pico_sdk.has_usb(make_sdk(tmp_path / "a")) and not pico_sdk.has_usb(make_sdk(tmp_path / "b", usb=False))


@pytest.mark.parametrize(
    ("cmake", "known"),
    [
        ("include(pico_sdk_import.cmake)", True),
        ("  include( cmake/pico_sdk_import.cmake )", True),
        ("include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)", True),
        ("# include(pico_sdk_import.cmake)", False),
        ("project(a)", False),
        ("if (PICO_SDK_PATH)\n\tinclude(cmake/pico_sdk_import.cmake)\nendif()", False),  # libwebsockets: a library of the computer first
        ("if(DEFINED ENV{PICO_SDK_PATH})\ninclude($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)\nelse()\ninclude(pico_sdk_import.cmake)\nendif()", True),
        ("if (NOT PICO_SDK_PATH)\nset(PICO_SDK_PATH x)\ninclude(pico_sdk_import.cmake)\nendif()", True),
        ("if (NOT PICO_SDK_PATH)\nset(PICO_SDK_PATH x)\nelseif (PICO_SDK_PATH)\ninclude(pico_sdk_import.cmake)\nendif()", False),
        ("if (PICO_BOARD)\nif (X)\nendif()\nendif()\ninclude(pico_sdk_import.cmake)", True),
        ("endif()\nif (X)\ninclude(pico_sdk_import.cmake)", True),
    ],
)
def test_a_project_is_known_by_what_it_includes(cmake, known):
    assert pico_sdk.is_pico(cmake) is known


def test_the_board_is_the_build_folders_then_the_projects_then_a_pico():
    cache, project = "PICO_BOARD:STRING=pico2_w\n", 'set(PICO_BOARD pico2 CACHE STRING "Board type")'
    assert pico_sdk.board_name(cache, project) == "pico2"  # the same chip and flash; its radio does not matter here
    assert pico_sdk.board_name("", project) == "pico2" and pico_sdk.board_name("", "") == "pico"
    assert pico_sdk.board_name("PICO_BOARD:STRING=pimoroni_tiny2350", project) == ""


def test_an_sdk_the_project_gets_itself_is_not_asked_for(tmp_path):
    """The extension's file is named by each project it makes, also where the extension never was."""
    assert pico_sdk.brings_its_own("set(PICO_SDK_FETCH_FROM_GIT on)") and not pico_sdk.brings_its_own("include(${picoVscode})", home=tmp_path)
    (tmp_path / ".pico-sdk/cmake").mkdir(parents=True)
    (tmp_path / ".pico-sdk/cmake/pico-vscode.cmake").touch()
    assert pico_sdk.brings_its_own("include(${picoVscode})", home=tmp_path)
    assert not pico_sdk.brings_its_own("include(pico_sdk_import.cmake)")
