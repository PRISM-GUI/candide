"""The boards' files, the project's, and what loads a chip."""

import pathlib
import tomllib

import pytest

from candide.core.trust import user_settings
from candide.plugins import mcu_boards
from candide.plugins.fpga_boards import BoardError
from candide.plugins.mcu_boards import Project, esp_chip, idf_target, is_idf, load_argv, names, read_board, read_project

STM32 = ["blackpill_f411", "nucleo_f411re", "nucleo_f446re", "nucleo_g474re", "nucleo_h743zi", "stm32f746g_disco", "stm32h7b3i_dk"]
ESP32 = ["esp32_devkitc", "esp32c3_devkitm", "esp32c6_devkitc", "esp32s31_korvo", "esp32s3_devkitc"]
PICO = ["pico", "pico2"]


def test_every_board_reads_and_says_where_it_was_read():
    assert names() == sorted([*STM32, *ESP32, *PICO])
    for name in names():
        board = read_board(name)
        said = tomllib.loads((mcu_boards._BUNDLED / f"{name}.toml").read_text())
        assert board.title and board.family == ("esp32" if name in ESP32 else "rp2" if name in PICO else "stm32")
        assert said["read_in"] and all(url.startswith("https://") for url in said["read_in"])


def test_openocd_writes_checks_and_starts_the_program():
    assert load_argv(read_board("nucleo_f446re"), "/bin/openocd", "build/blink.elf") == [
        "/bin/openocd", "-f", "board/st_nucleo_f4.cfg", "-c", "program {build/blink.elf} verify reset exit",
    ]


def test_a_board_without_a_programmer_is_loaded_by_its_own_usb():
    assert load_argv(read_board("blackpill_f411"), "dfu-util", "build/blink.bin") == [
        "dfu-util", "-d", "0483:df11", "-a", "0", "-s", "0x08000000:leave", "-D", "build/blink.bin",
    ]


def test_picotool_starts_a_pico_that_runs_a_program_again_to_load_it():
    assert load_argv(read_board("pico"), "picotool", "build/blink.elf") == ["picotool", "load", "-f", "-v", "-x", "build/blink.elf"]
    assert "BOOTSEL" in mcu_boards.LOADERS["picotool"].first


@pytest.mark.parametrize("image", ["a}; exec rm {b.elf", "a[exec x].elf", "$a.elf", "a\\b.elf", "a\nb.elf", "-a.elf", 'a".elf', "a;b.elf"])
def test_a_path_is_never_a_command_of_openocd(image):
    with pytest.raises(BoardError, match="letters, digits"):
        load_argv(read_board("nucleo_f446re"), "openocd", image)


def _own(text, name="mine"):
    folder = user_settings() / "boards" / "mcu"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toml").write_text(text)


def test_the_users_own_board_takes_the_place_of_candides():
    file = mcu_boards._BUNDLED / "blackpill_f411.toml"
    _own(file.read_text().replace('"dfu-util"', '"openocd"\nscripts = ["interface/stlink.cfg", "target/stm32f4x.cfg"]'), "blackpill_f411")
    assert read_board("blackpill_f411").scripts == ("interface/stlink.cfg", "target/stm32f4x.cfg")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"stm32"', '"avr"'),
        ('"openocd"', '"rm"'),
        ('"board/st_nucleo_f4.cfg"', '"../evil.cfg"'),
        ('"board/st_nucleo_f4.cfg"', '"-c shutdown"'),
        ('"0483:374b"', '"0483"'),
        ("size = 524288", "size = 0"),
        ("size = 524288", 'size = "a"'),
        ('title = "Nucleo-F446RE"', ""),
        ('title = "Nucleo-F446RE"', 'title = "a"\ncommand = "rm"'),
    ],
)
def test_a_board_that_says_something_else_is_refused(old, new):
    text = (mcu_boards._BUNDLED / "nucleo_f446re.toml").read_text()
    assert old in text
    _own(text.replace(old, new))
    with pytest.raises(BoardError, match="mine.toml"):
        read_board("mine")


def test_a_board_that_is_not_known_names_those_that_are():
    with pytest.raises(BoardError, match="no board named nucleo; there are blackpill_f411, "):
        read_board("nucleo")


def test_the_projects_file():
    assert read_project('board = "nucleo_f446re"\ncross = "cross/f4.ini"') == Project("nucleo_f446re", "", "cross/f4.ini")
    for wrong in ("", "board =", 'board = "a b"', 'board = "a"\ncross = "../x.ini"', 'board = "a"\ncross = "/x.ini"', 'board = "a"\nload = "rm"', "board = 3"):
        with pytest.raises(BoardError, match="board.toml"):
            read_project(wrong)


def test_an_esp_idf_project_is_known_by_what_it_includes():
    assert is_idf("cmake_minimum_required(VERSION 3.22)\ninclude($ENV{IDF_PATH}/tools/cmake/project.cmake)\n")
    assert is_idf("  include( $ENV{IDF_PATH}/tools/cmakev2/idf.cmake )")
    assert not is_idf("# include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(a)")


def test_its_chip_is_the_first_configuration_to_name_one():
    assert idf_target("", '# a\nCONFIG_IDF_TARGET="esp32s31"\n', 'CONFIG_IDF_TARGET="esp32c3"') == "esp32s31"
    assert idf_target("", "") == "esp32"
    assert [esp_chip(chip).title for chip in ("esp32", "esp32s31", "esp32c3")] == ["ESP32", "ESP32-S31", "ESP32-C3"]


def test_the_files_come_with_candide():
    assert mcu_boards._BUNDLED.is_relative_to(pathlib.Path(mcu_boards.__file__).parent.parent)
