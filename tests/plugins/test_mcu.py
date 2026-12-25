"""Microcontroller projects made from Candide's template, built by the real Meson and CMake: only the compilers, ESP-IDF and what
loads a board are fake ones. Nothing is plugged in."""

import os
import shutil
import sys

import pytest

from candide.core.new_project import generate
from candide.core.setup import Page, Typed
from candide.core.templates import own_templates
from candide.core.trust import Trust
from candide.plugins import cmake, esp_idf, mcu, mcu_boards, meson, pico_sdk
from candide.plugins.cpp_lang import _arguments
from candide.plugins.fpga_boards import BoardError
from candide.plugins.mcu import _help
from candide.plugins.mcu_boards import read_board
from conftest import write_program
from plugins.test_esp_idf import make_idf, make_python
from plugins.test_firmware import BLINK, elf
from plugins.test_fpga import new_core
from plugins.test_pico_sdk import make_sdk

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake compilers are scripts")

GCC = f"""
import pathlib, sys
args = sys.argv[1:]
if any("--version" in arg for arg in args):
    print("GNU ld (Fake) 2.45" if "-Wl,--version" in args else "arm-none-eabi-gcc (Fake) 15.2.0\\nCopyright (C) 2025 Free Software Foundation, Inc.")
elif "-dM" in args:
    print("#define __GNUC__ 15\\n#define __GNUC_MINOR__ 2\\n#define __GNUC_PATCHLEVEL__ 0\\n#define __arm__ 1")
elif "-c" in args and any("bad" in pathlib.Path(arg).read_text() for arg in args if arg.endswith("main.cpp")):
    print("../src/main.cpp:3:5: error: 'bad' was not declared in this scope")
    sys.exit(1)
elif "-o" in args:
    pathlib.Path(args[args.index("-o") + 1]).write_bytes({BLINK!r})
"""
LOADER = """
import os, pathlib, sys
with open("asked", "a") as asked:
    print(pathlib.Path(sys.argv[0]).name, *sys.argv[1:], *filter(None, [os.environ.get("ESPPORT")]), file=asked)
said, listed = pathlib.Path("said_loader"), pathlib.Path(__file__).with_name("listed")
if sys.argv[1:] == ["-l"] and listed.exists():
    print(listed.read_text())
if said.exists():
    sys.exit(said.read_text())
"""
AR = 'print("GNU ar (Fake) 2.45")'


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    for name, code in (("gcc", GCC), ("g++", GCC), ("ar", AR), ("strip", "")):
        write_program(bin, f"arm-none-eabi-{name}", code)
    for name in ("openocd", "dfu-util", "picotool"):
        write_program(bin, name, LOADER)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    for name in ("IDF_PATH", "PICO_SDK_PATH", "PICO_TOOLCHAIN_PATH", "PICO_SDK_FETCH_FROM_GIT"):
        monkeypatch.delenv(name, raising=False)
    return bin


def made(tmp_path, board, name="project", trusted=True, **answers):
    root = tmp_path / name
    generate(own_templates()[-1], root, {"project_name": "Blink", "board": board, **answers})
    if trusted:
        Trust().trust(root)
    return root


def opened(root, builder=meson):
    core = new_core(root)
    core.add_teardown(builder.activate(core))
    core.add_teardown(mcu.activate(core) or (lambda: None))
    return core


@pytest.fixture
def core(tmp_path, tools):
    core = opened(made(tmp_path, "nucleo_f446re"))
    yield core
    core.close()


def _asked(core):
    path = core.workspace.root / "asked"
    return path.read_text().splitlines() if path.exists() else []


def _openocd(scripts, board, image):
    asks = " ".join(mcu_boards._same_chip(read_board(board)))
    return f"openocd -f {scripts} {asks} -c program {{{image}}} verify reset exit"


def test_the_first_build_sets_the_folder_up_and_says_how_full_the_chip_is(core):
    board = core.board.now
    assert (board.title, board.usb, board.build, board.load, board.flash) == ("Nucleo-F446RE", ("0483:374b",), "meson.build", "mcu.load", "")
    assert core.workspace.active_build is None and board.note == ""
    result = core.commands.run("meson.build")
    assert result.exit_code == 0 and "0.0 % of the flash used, 0.0 % of the RAM" in str(result)
    model = core.commands.run("meson.model")
    assert core.board.now.note == result.note
    assert core.workspace.active_build.name == "build" and model.cross_files == (str(core.workspace.root / "cross.ini"),)
    assert next(option.value for option in model.options if option.name == "buildtype") == "debugoptimized"


def test_the_language_server_may_ask_the_boards_compilers(core, tools):
    core.commands.run("meson.build")
    folder = core.workspace.active_build
    asked = f"--query-driver={tools / 'arm-none-eabi-g++'},{tools / 'arm-none-eabi-gcc'}"
    assert _arguments(core, folder) == [f"--compile-commands-dir={folder.path}", asked]
    core.firmware._root = tools  # not trusted
    assert _arguments(core, folder) == [f"--compile-commands-dir={folder.path}"]


def test_what_does_not_compile_is_a_problem_and_is_not_loaded(core):
    main = core.workspace.root / "src" / "main.cpp"
    main.write_text(main.read_text() + "bad\n")
    result = core.commands.run("mcu.load")
    assert (result.exit_code != 0, result.errors) == (True, 1) and _asked(core) == []
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line) == ("src/main.cpp", 2)


def test_load_builds_first_and_writes_the_flash(core):
    result = core.commands.run("mcu.load")
    assert result.exit_code == 0 and "% of the flash used" in str(result)
    assert _asked(core) == [_openocd("board/st_nucleo_f4.cfg", "nucleo_f446re", "build/blink.elf")]


def test_a_board_that_does_not_answer_is_said_with_its_usb_rights(core, monkeypatch):
    monkeypatch.setattr(mcu.sys, "platform", "linux")
    (core.workspace.root / "said_loader").write_text("Error: open failed")
    shown = {}
    core.output.write = lambda run, lines, write=core.output.write: (shown.setdefault(run, []).extend(lines), write(run, lines))
    result = core.commands.run("mcu.load")
    assert result.exit_code == 1 and str(result).startswith("failed (")
    last = shown[max(shown)]  # a console shows the last run only: the loader's own words are there too
    assert last[:3] == ["Error: open failed", "", "Is the Nucleo-F446RE plugged in?"] and any("70-nucleo_f446re.rules" in line for line in last)


def test_another_chip_is_not_written_and_the_two_are_named(core):
    (core.workspace.root / "said_loader").write_text("Info : a\nCandide: another chip answers, 0x431")
    with pytest.raises(BoardError, match="nothing was written: the project is for the Nucleo-F446RE, which has the STM32F446RE, and the chip that answers is an STM32F411"):
        core.commands.run("mcu.load")


def test_a_chip_with_less_flash_is_not_written_by_its_usb(tmp_path, tools):
    core = opened(made(tmp_path, "blackpill_f411"))
    (tools / "listed").write_text('Found DFU: [0483:df11] ver=2200, alt=0, name="@Internal Flash  /0x08000000/04*016Kg,01*064Kg,01*128Kg"')
    with pytest.raises(BoardError, match="nothing was written.* one with 256 KB of flash, not 512"):
        core.commands.run("mcu.load")
    assert _asked(core) == ["dfu-util -l"]
    core.close()


def test_an_openocd_too_old_to_ask_the_chip_is_said():
    assert "0.12" in _help(read_board("nucleo_f446re"), ('invalid command name "read_memory"',), "linux")[0]


def test_the_help_says_what_to_do_and_is_never_run():
    board = read_board("nucleo_f446re")
    assert any("sudo tee /etc/udev/rules.d/70-nucleo_f446re.rules" in line and "374b" in line for line in _help(board, (), "linux"))
    assert _help(board, (), "darwin") == []
    assert "hold BOOT0" in _help(read_board("blackpill_f411"), (), "darwin")[0]
    esp = read_board("esp32c3_devkitm")
    assert _help(esp, ("A fatal error occurred",), "linux") == []
    assert any("usermod -a -G" in line for line in _help(esp, ("[Errno 13] Permission denied: '/dev/ttyUSB0'",), "linux"))


def test_a_board_without_a_programmer_gets_the_bytes_of_its_flash(tmp_path, tools):
    core = opened(made(tmp_path, "blackpill_f411"))
    assert core.commands.run("mcu.load").exit_code == 0
    assert _asked(core) == ["dfu-util -l", "dfu-util -d 0483:df11 -a 0 -s 0x08000000:leave -D build/blink.bin"]
    assert (core.workspace.root / "build" / "blink.bin").read_bytes() == b"code\xff\xff\xff\xffvar"
    core.close()


def test_nothing_is_built_or_set_up_in_a_folder_that_is_not_trusted(tmp_path, tools):
    core = opened(made(tmp_path, "nucleo_f446re", trusted=False))
    for command in ("meson.build", "mcu.load"):
        with pytest.raises(BoardError, match="trust this folder first"):
            core.commands.run(command)
    assert not (core.workspace.root / "build").exists()
    core.close()


def test_a_loader_that_is_missing_is_said_before_anything_is_built(core, tools, monkeypatch):
    monkeypatch.setenv("PATH", str(tools))
    (tools / "openocd").unlink()
    with pytest.raises(BoardError, match="OpenOCD is not installed: File > Set Up Tools"):
        core.commands.run("mcu.load")
    assert not (core.workspace.root / "build").exists()
    (check,) = [check for each in core.tool_checks for check in each() if check.title == "OpenOCD"]
    assert check.missing and check.needed and isinstance(check.fix, (Typed, Page))


def test_the_tools_are_looked_for(core, tools):
    checks = {check.title: check for each in core.tool_checks for check in each()}
    assert {title: check.found for title, check in checks.items()} == {
        "ARM compiler": str(tools / "arm-none-eabi-gcc"), "OpenOCD": str(tools / "openocd"),
    }


@pytest.mark.parametrize(
    ("project", "why"),
    [
        ('board = "nucleo"', "no board named nucleo; there are blackpill_f411"),
        ('board = "nucleo_f446re"\ncross = "cross.ini"\nprogram = "other"', 'which program goes in the Nucleo-F446RE\\? Write program = "..." in board.toml: blink'),
    ],
)
def test_a_project_that_names_what_is_not_there(core, project, why):
    core.commands.run("meson.build")
    (core.workspace.root / "board.toml").write_text(project)
    with pytest.raises(BoardError, match=why):
        core.commands.run("mcu.load")
    assert _asked(core) == []


def test_a_program_for_another_chip_is_not_written(core, monkeypatch):
    monkeypatch.setattr(mcu, "segments", lambda _data: mcu_segments(elf((0x24000000, 0x24000000, b"code", 4))))
    with pytest.raises(ValueError, match="part of it goes at 0x24000000, and the chip's flash is 512 KB from 0x8000000"):
        core.commands.run("mcu.load")
    assert _asked(core) == []


mcu_segments = mcu.segments


def test_the_window_is_told_when_the_project_names_another_board(core):
    seen = []
    core.workspace.observe_build(lambda _folder: seen.append(core.board.now.title))
    (core.workspace.root / "board.toml").write_text('board = "nucleo_f411re"')
    for told in list(core.workspace._observers):
        told({"board.toml"})
    assert seen == ["Nucleo-F411RE"]


# Projects Candide did not make


def _own_project(tmp_path, *boards):
    """As a firmware for two boards: an option says which, and a second program is for an emulator."""
    root = tmp_path / "firmware"
    for board in boards:
        (root / "boards" / board).mkdir(parents=True)
    choices = ", ".join(f"'{board}'" for board in boards)
    (root / "meson.options").write_text(f"option('board', type : 'combo', choices : [{choices}], value : '{boards[-1]}')\n")
    (root / "main.c").write_text("int main(void) { return 0; }\n")
    (root / "meson.build").write_text(
        "project('firmware', 'c')\nforeach end : ['.elf', '_renode.elf']\n  executable(get_option('board') + end, 'main.c')\nendforeach\n"
    )
    shutil.copy(made(tmp_path, "nucleo_f446re", "other") / "cross.ini", root)
    Trust().trust(root)
    return root


def test_a_firmware_for_several_boards_is_recognised_and_loaded(tmp_path, tools):
    core = opened(_own_project(tmp_path, "stm32f746g_disco", "stm32h7b3i_dk"))
    assert core.board.now.title == "STM32F746G-DISCO or STM32H7B3I-DK" and core.board.now.usb == ()
    assert "no build folder" in str(core.commands.run("mcu.load"))
    core.commands.run("meson.setup", name="one", cross_files=["cross.ini"])
    assert core.board.now.title == "STM32H7B3I-DK"
    assert [check.title for each in core.tool_checks for check in each()] == ["OpenOCD"]
    assert core.commands.run("mcu.load").exit_code == 0
    assert _asked(core) == [_openocd("interface/stlink.cfg -f target/stm32h7x_dual_bank.cfg", "stm32h7b3i_dk", "one/stm32h7b3i_dk.elf")]
    core.close()


def test_a_project_for_this_computer_is_left_alone(tmp_path):
    (tmp_path / "meson.build").write_text("project('a', 'c')")
    (tmp_path / "boards" / "chess").mkdir(parents=True)
    core = new_core(tmp_path)
    assert mcu.activate(core) is None and core.firmware is None
    assert "mcu.load" not in {info.name for info in core.commands.list()}


# ESP-IDF

IDF = """
macro(idf_build_set_property)
endmacro()
macro(project name)
  _project(${name} NONE)
  add_custom_target(app ALL COMMAND "${CMAKE_COMMAND}" -E env python "$ENV{IDF_PATH}/tools/make.py" ${name} WORKING_DIRECTORY "${CMAKE_BINARY_DIR}")
  add_custom_target(flash COMMAND python "$ENV{IDF_PATH}/tools/load.py" DEPENDS app WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}")
endmacro()
"""
MAKE = """
import json, os, pathlib, struct, sys
name = sys.argv[1]
pathlib.Path("project_description.json").write_text(json.dumps({"app_bin": name + ".bin", "app_elf": name + ".elf", "c_compiler": os.environ["C_FOR_THE_BOARD"]}))
pathlib.Path(name + ".bin").write_bytes(bytes(100))
pathlib.Path("partition_table").mkdir(exist_ok=True)
pathlib.Path("partition_table/partition-table.bin").write_bytes(struct.pack("<HBBII16sI", 0x50AA, 0, 0, 0x10000, 1000, b"factory", 0))
"""
PYTHON = f"""
import os, sys
if sys.argv[1:3] == ["-m", "esp_idf_size"]:
    print('{{"layout": [{{"name": "DRAM", "total": 200, "used": 50}}]}}')
else:
    os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])
"""


@pytest.fixture
def idf(tmp_path, tools, monkeypatch):
    folder = make_idf(tmp_path / "esp-idf")
    (folder / "tools" / "cmake" / "project.cmake").write_text(IDF)
    (folder / "tools" / "make.py").write_text(MAKE)
    (folder / "tools" / "load.py").write_text(LOADER)
    make_python(tmp_path / "espressif", code=PYTHON)
    monkeypatch.setenv("IDF_PATH", str(folder))
    monkeypatch.setenv("IDF_TOOLS_PATH", str(tmp_path / "espressif"))
    return folder


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_an_esp_idf_project_is_built_in_its_environment_and_loaded(tmp_path, idf, tools, monkeypatch):
    compilers = [str(write_program(tools, f"riscv32-esp-elf-{name}", "")) for name in ("g++", "gcc")]
    monkeypatch.setenv("C_FOR_THE_BOARD", compilers[1])
    core = opened(made(tmp_path, "esp32c3_devkitm"), cmake)
    assert core.board.now.title == "ESP32-C3-DevKitM-1"
    result = core.commands.run("mcu.load")
    assert result.exit_code == 0, result
    assert "10.0 % of its place in the flash used, 25.0 % of the RAM" in str(result)
    assert _asked(core) == ["load.py"]
    assert result.command.endswith(f"--build {core.workspace.root / 'build'} --target flash")
    assert core.firmware.compilers(core.workspace.active_build.path) == compilers
    core.serial.device = "/dev/ttyUSB7"  # opened in the Board panel
    core.commands.run("mcu.load")
    assert _asked(core) == ["load.py", "load.py /dev/ttyUSB7"]
    core.close()


def test_an_esp_idf_project_says_its_chip_when_it_names_no_board(tmp_path, idf):
    root = made(tmp_path, "esp32s31_korvo")
    (root / "board.toml").unlink()
    core = opened(root, cmake)
    assert core.board.now.title == "ESP32-S31"
    (root / "sdkconfig").write_text('CONFIG_IDF_TARGET="esp32c6"\n')
    core.workspace.set_active_build(None)
    assert core.board.now.title == "ESP32-C6"
    core.close()


def test_without_esp_idf_the_build_says_how_to_get_it(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(esp_idf, "find", lambda: None)
    core = opened(made(tmp_path, "esp32c3_devkitm"), cmake)
    with pytest.raises(BoardError, match="ESP-IDF is not installed: File > Set Up Tools"):
        core.commands.run("cmake.build")
    (check,) = [check for each in core.tool_checks for check in each()]
    assert (check.title, check.missing, check.needed) == ("ESP-IDF", True, True) and isinstance(check.fix, (Typed, Page))
    core.close()


def test_an_esp_idf_installed_for_other_chips_says_the_command(tmp_path, idf, tools):
    core = opened(made(tmp_path, "esp32c3_devkitm"), cmake)
    checks = [check for each in core.tool_checks for check in each()]
    if shutil.which("riscv32-esp-elf-gcc") is None:
        assert [(check.title, check.missing) for check in checks] == [("ESP-IDF", False), ("ESP32-C3 compiler", True)]
        assert checks[1].fix == Typed(f'"{idf / "install.sh"}" esp32c3')
    write_program(tools, "riscv32-esp-elf-gcc", "")
    assert [check.missing for each in core.tool_checks for check in each()] == [False]
    (idf / "tools" / "broken").touch()
    (check,) = [check for each in core.tool_checks for check in each()]
    assert check.missing and "no installed versions" in check.problem
    core.close()


# The Pico SDK

PICO_BLINK = elf((0x10000000, 0x10000000, b"code" * 1000, 4000), (0x20000000, 0x10000FA0, b"var", 26624))
BOOT = elf((0x20041F00, 0x20041F00, b"boot", 4))
SDK = """
set(CMAKE_SYSTEM_NAME Generic)
foreach(language C CXX ASM)
  set(CMAKE_${language}_COMPILER_ID_RUN 1)
  set(CMAKE_${language}_COMPILER_FORCED 1)
endforeach()
set(CMAKE_C_COMPILER arm-none-eabi-gcc)
set(CMAKE_CXX_COMPILER arm-none-eabi-g++)
set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)
macro(pico_sdk_init)
  add_library(pico_stdlib INTERFACE)
  file(WRITE ${CMAKE_BINARY_DIR}/boot.c "")
  add_executable(bs2_default ${CMAKE_BINARY_DIR}/boot.c)
endmacro()
function(pico_enable_stdio_usb)
endfunction()
function(pico_add_extra_outputs name)
  set_target_properties(${name} PROPERTIES SUFFIX .elf)
endfunction()
"""


@pytest.fixture
def sdk(tmp_path, tools, monkeypatch):
    folder = make_sdk(tmp_path / "pico-sdk")
    (folder / "pico_sdk_init.cmake").write_text(SDK)
    code = GCC.replace(repr(BLINK), f"{BOOT!r} if 'bs2_default' in ' '.join(args) else {PICO_BLINK!r}")
    for name in ("gcc", "g++"):
        write_program(tools, f"arm-none-eabi-{name}", code)
    monkeypatch.setenv("PICO_SDK_PATH", str(folder))
    return folder


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_a_pico_project_is_built_with_the_sdk_and_loaded(tmp_path, sdk, tools):
    core = opened(made(tmp_path, "pico"), cmake)
    assert (core.board.now.title, core.board.now.usb) == ("Raspberry Pi Pico", ())  # it shows on USB as its program likes
    result = core.commands.run("mcu.load")
    assert result.exit_code == 0, result
    assert "0.2 % of the flash used, 9.8 % of the RAM" in str(result)
    assert _asked(core) == ["picotool load -f -v -x build/blink.elf"]
    assert core.firmware.compilers(core.workspace.active_build.path) == [str(tools / "arm-none-eabi-g++"), str(tools / "arm-none-eabi-gcc")]
    core.close()


def test_a_pico_project_that_names_no_board_says_it_to_the_sdk(tmp_path, sdk):
    root = made(tmp_path, "pico2")
    (root / "board.toml").unlink()
    core = opened(root, cmake)
    assert core.board.now.title == "Raspberry Pi Pico 2"
    cmake_lists = root / "CMakeLists.txt"
    cmake_lists.write_text(cmake_lists.read_text().replace("pico2", "my_own_rp2040"))
    core.workspace.set_active_build(None)
    assert core.board.now.title == "Microcontroller"
    core.close()


def test_without_the_pico_sdk_the_build_says_how_to_get_it(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(pico_sdk, "find", lambda: None)
    core = opened(made(tmp_path, "pico"), cmake)
    with pytest.raises(BoardError, match="the Pico SDK is not installed: File > Set Up Tools"):
        core.commands.run("cmake.build")
    checks = {check.title: check for each in core.tool_checks for check in each()}
    assert {title: check.missing for title, check in checks.items()} == {"Pico SDK": True, "ARM compiler": False, "picotool": False}
    assert isinstance(checks["Pico SDK"].fix, (Typed, Page))
    core.close()


def test_a_pico_sdk_without_its_usb_part_says_the_command(tmp_path, sdk):
    shutil.rmtree(sdk / "lib")
    core = opened(made(tmp_path, "pico"), cmake)
    (check,) = [check for each in core.tool_checks for check in each() if check.missing]
    assert check.title == "Pico SDK" and check.fix == Typed(f'git -C "{sdk}" submodule update --init lib/tinyusb')
    core.close()


def test_a_pico_that_does_not_answer_is_said_with_its_button():
    said = _help(read_board("pico2"), (), "linux")
    assert "hold BOOTSEL" in said[0]
    (rule,) = [line for line in said if "udev/rules.d" in line]
    assert "2e8a" in rule and "idProduct" not in rule  # another number while its program runs
