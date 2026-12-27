"""Boards known by their chip only: one's own, or that of a project STM32CubeMX made."""

import sys

import pytest

from candide.core.trust import Trust
from candide.plugins import make, mcu
from candide.plugins.firmware import Memory
from candide.plugins.fpga_boards import BoardError
from candide.plugins.mcu_boards import names, openocd_argv, read_project
from candide.plugins.stm32_chips import chip_board, chip_of_scripts, cube_board, linker_flash, linker_ram, short_name
from plugins.test_fpga import new_core
from plugins.test_mcu import _asked, tools  # noqa: F401

SCRIPT = """
MEMORY
{
  RAM (xrw) : ORIGIN = 0x20000000, LENGTH = 320K
  ITCMRAM (xrw) : ORIGIN = 0x00000000, LENGTH = 16K
  FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 1024K
}
"""


@pytest.mark.parametrize("chip, target, flash", [
    ("STM32F446RE", "stm32f4x.cfg", 512), ("STM32F103C8", "stm32f1x.cfg", 64), ("STM32F103C8T6", "stm32f1x.cfg", 64), ("STM32L053R8", "stm32l0.cfg", 64),
    ("STM32L152RE", "stm32l1.cfg", 512), ("STM32G474RE", "stm32g4x.cfg", 512), ("STM32WB55RG", "stm32wbx.cfg", 1024), ("STM32H743ZI", "stm32h7x_dual_bank.cfg", 2048),
])
def test_a_chips_name_says_how_it_is_loaded(chip, target, flash):
    board = chip_board(chip)
    assert board.scripts == board.debug == ("interface/stlink.cfg", f"target/{target}")
    assert board.flash == Memory(0x08000000, flash << 10) and board.title == chip


def test_the_kind_of_an_h7_is_asked_before_it_is_written():
    assert chip_board("STM32H743ZI").chip_id.says == 0x450
    assert chip_board("STM32H7B3LI").chip_id.says == 0x480
    assert chip_board("STM32F446RE").chip_id is None
    with pytest.raises(BoardError, match="this kind of H7"):
        chip_board("STM32H7S3L8")


@pytest.mark.parametrize("chip, why", [("STM32F446", "is whole"), ("STM32F446RE; exit", "is whole"), ("ATSAMD21", "is whole"), ("STM32N657X0", "is whole"), ("STM32W108C8", "does not know how")])
def test_a_chip_it_cannot_load_is_refused(chip, why):
    with pytest.raises(BoardError, match=why):
        chip_board(chip)


def test_the_probe_is_one_openocd_has():
    argv = openocd_argv("openocd", chip_board("STM32F446RE", "jlink").scripts, [])
    assert argv[1:7] == ["-f", "interface/jlink.cfg", "-c", "transport select swd", "-f", "target/stm32f4x.cfg"]
    assert "transport select swd" not in openocd_argv("openocd", chip_board("STM32F446RE").scripts, [])
    with pytest.raises(BoardError, match="probe is"):
        chip_board("STM32F446RE", "../mine")


def test_the_board_of_a_cube_project():
    assert cube_board("board=NUCLEO-F446RE\nMcu.UserName=STM32F446RETx\n", names()).name == "nucleo_f446re"
    board = cube_board("board=custom\nMcu.Name=STM32F746NGHx\nMcu.UserName=STM32F746NGHx\n", names())
    assert (board.name, board.chip) == ("", "STM32F746NG")
    assert cube_board("Mcu.Name=STM32F103C(8-B)Tx\nMcu.UserName=STM32F103C8Tx\n", names()).chip == "STM32F103C8"
    assert cube_board("Mcu.Name=STM32F103C(8-B)Tx\n", names()) is None
    assert cube_board("", names()) is None


def test_a_short_name_and_the_ram():
    assert short_name("STM32F746NGH6") == "STM32F746NG" and short_name("x") == "x"
    assert linker_ram(SCRIPT) == Memory(0x20000000, 320 << 10)
    assert linker_ram("nothing") == Memory(0, 0)


@pytest.mark.parametrize("paths, chip", [
    (["ld/STM32F746NGHx_FLASH.ld", "ld/STM32F746NGHX_RAM.ld", "other.ld"], "STM32F746NG"), (["STM32F746NGHx_FLASH.ld", "STM32F103C8Tx_FLASH.ld"], ""),
    (["f4/stm32f429.ld", "stm32f429_2.ld", "cortex-m.ld"], "STM32F429"), (["stm32f429.ld", "STM32F746NGHx_FLASH.ld"], "STM32F746NG"), (["stm32f429.ld"], "STM32F429"), (["stm32f429.ld", "stm32f746.ld"], ""),
    (["stm32_flash.ld", "STM32F4.ld", "STM32F746NGHx.c"], ""), ([], ""),
])
def test_the_linker_script_of_a_project_names_its_chip(paths, chip):
    assert chip_of_scripts(paths) == chip


def test_a_chip_known_by_its_line_has_the_flash_the_script_says():
    script = "MEMORY\n{\n\trom (rx) : ORIGIN = 0x08000000, LENGTH = 1024K\n\tram (rwx) : ORIGIN = 0x20000000, LENGTH = 128K\n\tccm (rwx) : ORIGIN = 0x10000000, LENGTH = 64K\n}\n"
    assert linker_flash(script) == Memory(0x08000000, 1 << 20) and linker_ram(script) == Memory(0x20000000, 128 << 10)
    board = chip_board("STM32F429", flash=linker_flash(script))
    assert (board.title, board.flash.size, board.scripts[1]) == ("STM32F429", 1 << 20, "target/stm32f4x.cfg")
    assert chip_board("STM32H743", flash=Memory(0x08000000, 2 << 20)).scripts[1] == "target/stm32h7x_dual_bank.cfg"
    with pytest.raises(BoardError, match="is whole"):
        chip_board("STM32F429", flash=linker_flash("nothing"))


def test_board_toml_names_a_board_or_a_chip():
    assert read_project('chip = "STM32F446RE"\nprobe = "jlink"').probe == "jlink"
    for wrong in ('board = "a"\nchip = "b"', 'program = "a"', 'board = "a"\nprobe = "jlink"'):
        with pytest.raises(BoardError):
            read_project(wrong)


MAKEFILE = """TARGET = blinky
BUILD_DIR = build
CC = arm-none-eabi-gcc
all: $(BUILD_DIR)/$(TARGET).elf

$(BUILD_DIR)/main.o: Core/Src/main.c Makefile | $(BUILD_DIR)
\t$(CC) -c -mcpu=cortex-m7 $< -o $@

$(BUILD_DIR)/$(TARGET).elf: $(BUILD_DIR)/main.o Makefile
\t$(CC) $(BUILD_DIR)/main.o -TSTM32F746NGHx_FLASH.ld -o $@

$(BUILD_DIR):
\tmkdir $@
"""


CUSTOM = "board=custom\nMcu.Name=STM32F746NGHx\nMcu.UserName=STM32F746NGHx\n"


def cube_project(root, ioc=CUSTOM):
    (root / "Core/Src").mkdir(parents=True)
    (root / "Core/Src/main.c").write_text("int main(void) { return 0; }\n")
    (root / "Makefile").write_text(MAKEFILE)
    (root / "STM32F746NGHx_FLASH.ld").write_text(SCRIPT)
    (root / "blinky.ioc").write_text(ioc)
    Trust().trust(root)
    core = new_core(root)
    core.add_teardown(make.activate(core))
    core.add_teardown(mcu.activate(core) or (lambda: None))
    return core


@pytest.mark.skipif(sys.platform == "win32", reason="the fake compilers are scripts")
@pytest.mark.parametrize("ioc", [CUSTOM, ""], ids=["cube", "linker script"])
def test_a_project_of_cubemx_with_a_makefile_is_built_and_loaded(tmp_path, tools, ioc):  # noqa: F811
    core = cube_project(tmp_path / "cube", ioc)
    board = core.board.now
    assert (board.title, board.build, board.load, board.debug) == ("STM32F746NG", "make.build", "mcu.load", "mcu.debug")
    assert "0483:374b" in board.usb
    result = core.commands.run("make.build")
    assert result.exit_code == 0 and "% of the flash used" in result.note and "% of the RAM" in result.note
    assert core.board.now.note and core.board.now.note in result.note
    result = core.commands.run("mcu.load")
    assert result.exit_code == 0, result
    assert _asked(core)[-1].startswith("openocd -f interface/stlink.cfg -f target/stm32f7x.cfg")
    assert _asked(core)[-1].endswith("program {build/blinky.elf} verify reset exit")
    core.close()


@pytest.mark.parametrize("script, title", [(SCRIPT, "STM32F429"), ("INCLUDE cortex-m.ld\n", "")], ids=["whole", "without the flash"])
def test_a_script_named_by_the_line_of_the_chip(tmp_path, script, title):
    (tmp_path / "Makefile").write_text("all:\n")
    (tmp_path / "ld").mkdir()
    (tmp_path / "ld/stm32f429.ld").write_text(script)
    Trust().trust(tmp_path)
    core = new_core(tmp_path)
    core.add_teardown(mcu.activate(core) or (lambda: None))
    assert (core.board.now.title if core.board.now else "") == title
    if title:
        assert (core.board.now.load, core.board.now.debug) == ("mcu.load", "mcu.debug")
    core.close()


def test_a_makefile_alone_is_no_board(tmp_path):
    (tmp_path / "Makefile").write_text("all:\n")
    (tmp_path / "notes.ioc").write_text("nothing")
    core = new_core(tmp_path)
    assert mcu.activate(core) is None
    core.close()
