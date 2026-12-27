"""Microcontroller projects made from Candide's template, built by the real Meson and CMake: only the compilers, ESP-IDF and what
loads a board are fake ones. Nothing is plugged in."""

import json
import os
import pathlib
import shlex
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from candide.core import chip_files
from candide.core.download import DownloadError
from candide.core.new_project import generate
from candide.core.setup import Page, Typed
from candide.core.templates import own_templates
from candide.core.tools import tools_dir
from candide.core.trust import Trust
from candide.plugins import cmake, debug, esp_idf, mcu, mcu_boards, mcu_debug, meson, pico_sdk, run
from candide.plugins.cpp_lang import _arguments
from candide.plugins.fpga_boards import BoardError
from candide.plugins.mcu import _help
from candide.plugins.mcu_boards import read_board
from candide.plugins.run import executable_path
from conftest import write_program
from plugins.test_debug import FAKE, _paused, _status, _wait, with_fake_debugger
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
if sys.argv[1:2] == ["boards"]:
    if "\\t" in sys.argv[-1] and pathlib.Path(__file__).with_name("older").exists():
        sys.exit("KeyError: 'qualifiers'")
    print(pathlib.Path(__file__).with_name("boards").read_text())
    sys.exit()
with open("asked", "a") as asked:
    print(pathlib.Path(sys.argv[0]).name, *sys.argv[1:], *filter(None, [os.environ.get("ESPPORT")]), file=asked)
said, listed = pathlib.Path("said_loader"), pathlib.Path(__file__).with_name("listed")
if sys.argv[1:] == ["-l"] and listed.exists():
    print(listed.read_text())
if said.exists():
    sys.exit(said.read_text())
"""
GDB = f"""
import os, sys
if "-batch" in sys.argv:
    print("candide: yes")
else:
    os.execv({sys.executable!r}, [{sys.executable!r}, {FAKE!r}])
"""
AR = 'print("GNU ar (Fake) 2.45")'


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    for name, code in (("gcc", GCC), ("g++", GCC), ("ar", AR), ("strip", "")):
        write_program(bin, f"arm-none-eabi-{name}", code)
    for name, code in (("openocd", LOADER), ("dfu-util", LOADER), ("picotool", LOADER), ("arm-none-eabi-gdb", GDB)):
        write_program(bin, name, code)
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
    asks = " ".join(f"-c {step}" for step in mcu_boards._same_chip(read_board(board)))
    return f"openocd -f {scripts} -c gdb_port disabled -c telnet_port disabled -c tcl_port disabled {asks} -c program {{{image}}} verify reset exit"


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
        "ARM compiler": str(tools / "arm-none-eabi-gcc"), "OpenOCD": str(tools / "openocd"), "ARM debugger": str(tools / "arm-none-eabi-gdb"),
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
    assert [check.title for each in core.tool_checks for check in each()] == ["OpenOCD", "ARM debugger"]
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


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_one_of_several_esp_idf_projects_below_is_set_up_in_its_environment(tmp_path, idf, tools, monkeypatch):
    """A library of drivers with a demonstration in each folder, as most of them are published."""
    root = tmp_path / "drivers"
    for name in ("Blink", "Scroll"):
        shutil.copytree(made(tmp_path, "esp32c3_devkitm", name), root / name)
        (root / name / "board.toml").unlink()
        shutil.rmtree(root / name / ".git", ignore_errors=True)
    Trust().trust(root)
    core = new_core(root)
    mcu.activate(core)
    cmake.activate(core)
    assert core.firmware.first_setup() is None and not core.firmware.sets_itself_up()  # the user says which
    assert core.commands.run("cmake.setup", name="Scroll/build", source="Scroll").exit_code == 0
    core.wait_until_posted()
    assert core.board.now.title.startswith("ESP32")
    core.close()


def test_the_compiler_of_an_espressif_chip_comes_from_esp_idf(tmp_path, idf):
    core = opened(made(tmp_path, "esp32c3_devkitm"), cmake)
    assert core.firmware.command_for("xtensa-esp32s3-elf-g++") == f'"{idf / 'install.sh'}" esp32s3'
    assert core.firmware.command_for("riscv32-esp-elf-gcc").endswith(" esp32c3")
    assert core.firmware.command_for("arm-none-eabi-gcc") == ""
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
    assert {title: check.missing for title, check in checks.items()} == {"Pico SDK": True, "ARM compiler": False, "picotool": False, "OpenOCD": False, "ARM debugger": False}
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


# Zephyr

ZEPHYR_PACKAGE = r"""
if(NOT BOARD)
  message(FATAL_ERROR "BOARD is not set")
endif()
set(CACHED_BOARD ${BOARD} CACHE STRING "the board Zephyr builds for")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/prj.conf)
file(STRINGS ${CMAKE_CURRENT_SOURCE_DIR}/prj.conf unmet REGEX BT_PERIPHERAL)
if(unmet)
  message("\nwarning: BT_PERIPHERAL (defined at subsys/bluetooth/Kconfig:68) was assigned the value 'y' but got\nthe value 'n'. See http://x\n")
endif()
message("Merged configuration '${CMAKE_CURRENT_SOURCE_DIR}/prj.conf'\nKconfig header saved to 'autoconf.h'")
if(BOARD MATCHES "^native_sim")
  return()
endif()
set(CMAKE_SYSTEM_NAME Generic)
foreach(language C CXX ASM)
  set(CMAKE_${language}_COMPILER_ID_RUN 1)
  set(CMAKE_${language}_COMPILER_FORCED 1)
endforeach()
set(CMAKE_C_COMPILER arm-none-eabi-gcc)
"""
APPLICATION = r"""
cmake_minimum_required(VERSION 3.20)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(blink C)
file(WRITE ${CMAKE_BINARY_DIR}/main.c "int main(void) { return 0; }\n")
if(BOARD MATCHES "^native_sim")
  add_executable(zephyr_pre0 ${CMAKE_BINARY_DIR}/main.c)
  set_target_properties(zephyr_pre0 PROPERTIES OUTPUT_NAME zephyr SUFFIX .elf RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/zephyr)
  add_custom_target(native_runner_executable ALL COMMAND ${CMAKE_COMMAND} -E copy zephyr/zephyr.elf zephyr/zephyr.exe DEPENDS zephyr_pre0)
  return()
endif()
add_executable(zephyr_final ${CMAKE_BINARY_DIR}/main.c)
set_target_properties(zephyr_final PROPERTIES OUTPUT_NAME zephyr SUFFIX .elf RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/zephyr)
if(BOARD MATCHES "^qemu_")
  add_custom_target(run_qemu COMMAND ${CMAKE_COMMAND} -E echo "Hello from the emulator" DEPENDS zephyr_final USES_TERMINAL)
  add_custom_target(debugserver_qemu COMMAND qemu-system-arm -nographic -S -gdb tcp::1234 -kernel ${CMAKE_BINARY_DIR}/zephyr/zephyr.elf DEPENDS zephyr_final USES_TERMINAL)
endif()
"""


@pytest.fixture
def zephyr_base(tmp_path, tools, monkeypatch):
    """Zephyr, with the boards these tests build for, and a `west` that says what it was asked."""
    folder = tmp_path / "zephyr"
    (folder / "share" / "zephyr-package" / "cmake").mkdir(parents=True)
    (folder / "share" / "zephyr-package" / "cmake" / "ZephyrConfig.cmake").write_text(ZEPHYR_PACKAGE)
    for vendor, name, title in (
        ("espressif", "esp32c3_devkitm", "ESP32C3 DevKitM"),
        ("st", "nucleo_f446re", "Nucleo F446RE"),
        ("nordic", "nrf5340dk", "nRF5340 DK"),
    ):
        (folder / "boards" / vendor / name).mkdir(parents=True)
        (folder / "boards" / vendor / name / "board.yml").write_text(f"board:\n  name: {name}\n  full_name: {title}\n")
    monkeypatch.setenv("ZEPHYR_BASE", str(folder))
    for said in ("ZEPHYR_SDK_INSTALL_DIR", "ZEPHYR_TOOLCHAIN_VARIANT", "GNUARMEMB_TOOLCHAIN_PATH"):
        monkeypatch.delenv(said, raising=False)
    write_program(tools, "west", LOADER)
    (tools / "boards").write_text(
        "esp32c3_devkitm\tESP32C3 DevKitM\tesp32c3\tNone\tNone\nnucleo_f446re\tNucleo F446RE\tstm32f446xx\tNone\tNone\n"
        "nrf5340dk\tnRF5340 DK\tnrf5340\tNone\tNone\n"
    )
    return folder


def make_application(root):
    """An application of Zephyr, as a project of the user's: its files say nothing about a board."""
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.c").write_text("int main(void) { return 0; }\n")
    (root / "prj.conf").write_text("CONFIG_GPIO=y\n")
    (root / "CMakeLists.txt").write_text(APPLICATION)
    Trust().trust(root)
    return root


def _cache(core, name="build"):
    return (core.workspace.root / name / "CMakeCache.txt").read_text()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_a_zephyr_project_is_built_for_a_board_and_loaded(tmp_path, zephyr_base, tools):
    core = opened(make_application(tmp_path / "blink"), cmake)
    assert [each["name"] for each in core.commands.run("mcu.boards")] == ["esp32c3_devkitm", "nrf5340dk", "nucleo_f446re"]
    assert core.board.now.title == "Zephyr"  # no build folder says which board yet
    result = core.commands.run("mcu.build_for", board="nucleo_f446re")
    assert result.exit_code == 0, result
    assert "CACHED_BOARD:STRING=nucleo_f446re" in _cache(core)
    assert core.board.now.title == "Nucleo-F446RE"  # one of Candide's, of the same name
    loaded = core.commands.run("mcu.load")
    assert loaded.exit_code == 0, loaded
    assert "% of the flash used" in str(loaded)
    assert _asked(core) == [_openocd("board/st_nucleo_f4.cfg", "nucleo_f446re", "build/zephyr/zephyr.elf")]
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_another_board_gets_a_folder_of_its_own_and_west_loads_it(tmp_path, zephyr_base, tools):
    core = opened(make_application(tmp_path / "blink"), cmake)
    assert core.commands.run("mcu.build_for", board="nucleo_f446re").exit_code == 0
    made = core.commands.run("mcu.build_for", board="nrf5340dk")
    assert made.exit_code == 0, made
    assert sorted(path.name for path in core.workspace.root.glob("build*")) == ["build", "build-nrf5340dk"]
    assert "CACHED_BOARD:STRING=nrf5340dk" in _cache(core, "build-nrf5340dk")
    assert core.board.now.title == "nRF5340 DK"  # a board of Zephyr's own, that Candide has no file for
    loaded = core.commands.run("mcu.load")
    assert loaded.exit_code == 0, loaded
    assert _asked(core) == ["west flash -d build-nrf5340dk"]
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_a_folder_that_is_there_for_the_board_is_made_active_and_built(tmp_path, zephyr_base, tools):
    core = opened(make_application(tmp_path / "blink"), cmake)
    core.commands.run("mcu.build_for", board="nucleo_f446re")
    core.commands.run("mcu.build_for", board="nrf5340dk")
    assert core.workspace.active_build.name == "build-nrf5340dk"
    result = core.commands.run("mcu.build_for", board="nucleo_f446re")
    assert result.exit_code == 0, result
    assert core.workspace.active_build.name == "build"
    assert sorted(path.name for path in core.workspace.root.glob("build*")) == ["build", "build-nrf5340dk"]
    with pytest.raises(BoardError, match="no board named a b"):
        core.commands.run("mcu.build_for", board="a b")
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_the_board_that_was_chosen_is_built_when_the_window_is_slow_to_take_its_folder(tmp_path, zephyr_base, tools, monkeypatch):
    core = opened(make_application(tmp_path / "blink"), cmake)
    window = ThreadPoolExecutor(1)
    monkeypatch.setattr(core, "_poster", lambda call: window.submit(lambda: (time.sleep(0.2), call())))
    for board, folder in (("nucleo_f446re", "build"), ("nrf5340dk", "build-nrf5340dk"), ("nucleo_f446re", "build")):
        result = core.commands.run("mcu.build_for", board=board)
        assert result.exit_code == 0 and result.command.endswith(f"/{folder}"), (board, result)
    window.shutdown()
    monkeypatch.setattr(core, "_poster", None)
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_a_zephyr_module_is_built_from_its_application(tmp_path, zephyr_base, tools):
    """As in Zephyr's own example-application: what is at the top is for Zephyr's build to read, and the program is in `app/`."""
    root = tmp_path / "module"
    make_application(root / "app")
    make_application(root / "tests" / "one")
    Trust().trust(root)
    (root / "zephyr").mkdir()
    (root / "zephyr" / "module.yml").write_text("build:\n  cmake: .\n")
    (root / "CMakeLists.txt").write_text("add_subdirectory(drivers)\n")
    core = opened(root, cmake)
    assert core.board.now.title == "Zephyr" and core.firmware.chooses_board()
    made = core.commands.run("mcu.build_for", board="nrf5340dk")
    assert made.exit_code == 0, made
    assert "module/app\n" in _cache(core)
    assert core.board.now.load == "mcu.load"
    core.commands.run("mcu.load")
    assert _asked(core) == ["west flash -d build"]
    core.close()


@pytest.mark.skipif(not shutil.which("cmake") or not shutil.which("cc"), reason="no CMake, or no compiler")
def test_a_zephyr_program_for_this_computer_is_run_as_any_other(tmp_path, zephyr_base):
    core = opened(make_application(tmp_path / "blink"), cmake)
    made = core.commands.run("mcu.build_for", board="native_sim/native/64")
    assert made.exit_code == 0, made
    model = core.commands.run("cmake.model")
    assert [target.name for target in model.targets if target.type == "executable"] == ["native_runner_executable"]
    assert executable_path(model, "native_runner_executable").is_file()
    assert core.board.now is None and core.firmware.chooses_board()  # nothing to load; another board can still be chosen
    (tmp_path / ".west").mkdir()
    tmp_path.chmod(0o777)
    for command, given in (("cmake.build", {}), ("cmake.setup", {"name": "other", "options": ["BOARD=native_sim"]})):
        with pytest.raises(ValueError, match="of another user"):
            core.commands.run(command, **given)
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_a_zephyr_program_for_an_emulated_board_runs_in_the_emulator(tmp_path, zephyr_base, monkeypatch):
    core = opened(make_application(tmp_path / "blink"), cmake)
    core.add_teardown(run.activate(core) or (lambda: None))
    core.commands.run("mcu.build_for", board="qemu_cortex_m3")
    (target,) = (each for each in core.commands.run("cmake.model").targets if each.name == "run_qemu")
    assert target.runs and target.type == "emulated program"
    core.commands.run("run.target", target="run_qemu")
    assert "Hello from the emulator" in "\n".join(core.output.last("run")[1])
    core.add_teardown(debug.activate(core) or (lambda: None))
    started = []
    monkeypatch.setattr(core, "attach_debugger", lambda *said: started.append(said) or (lambda: None))
    monkeypatch.setattr(mcu.zephyr_emulator, "gdb", lambda _cache, program, _outside: str(program))
    assert core.commands.run("debug.target", target="run_qemu") is None
    ((adapter, launch, title, again, _environment),) = started
    program = core.workspace.root / "build/zephyr/zephyr.elf"
    assert program.is_file() and adapter.command[0] == str(program) and launch["program"] == str(program)
    assert "-gdb stdio" in launch["target"] and title.startswith("Debugging in the emulator of ") and again == ""
    with (core.workspace.root / "CMakeLists.txt").open("a") as written:
        written.write('message(FATAL_ERROR "no such thing")\n')
    assert core.commands.run("run.target", target="run_qemu").startswith("Not started")
    assert any("no such thing" in fact.message for fact in core.facts.all("diagnostic"))  # as of any build
    (tmp_path / ".west").mkdir()
    tmp_path.chmod(0o777)
    with pytest.raises(ValueError, match="of another user"):
        core.commands.run("run.target", target="run_qemu")
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_an_option_that_zephyr_went_on_without_stays_a_warning_until_it_is_mended(tmp_path, zephyr_base):
    core = opened(make_application(tmp_path / "blink"), cmake)
    options, said = core.workspace.root / "prj.conf", "BT_PERIPHERAL was assigned the value 'y' but got the value 'n'."
    options.write_text("CONFIG_GPIO=y\nCONFIG_BT_PERIPHERAL=y\n")
    shown = lambda: [(fact.location.path, fact.location.range.start.line, fact.message) for fact in core.facts.all("diagnostic")]
    core.commands.run("mcu.build_for", board="nrf5340dk")
    assert shown() == [("prj.conf", 1, said)]
    core.commands.run("cmake.build")  # nothing is read again
    assert shown() == [("prj.conf", 1, said)]
    options.write_text("CONFIG_GPIO=y\n")
    os.utime(options, (time.time() + 5,) * 2)
    core.commands.run("cmake.build")
    assert shown() == []
    core.close()


def test_an_application_in_a_folder_below_is_not_set_up_in_a_workspace_of_another_user(tmp_path, zephyr_base):
    make_application(tmp_path / "all" / "one")
    make_application(tmp_path / "all" / "two")
    core = opened(tmp_path / "all", cmake)
    (tmp_path / ".west").mkdir()
    tmp_path.chmod(0o777)
    with pytest.raises(ValueError, match="of another user"):
        core.commands.run("cmake.setup", name="build", source="two", options=["BOARD=nrf5340dk"])
    core.close()


def test_the_boards_are_listed_by_an_older_west_and_by_none(tmp_path, zephyr_base, tools):
    core = opened(make_application(tmp_path / "blink"), cmake)
    (tools / "older").touch()
    (tools / "boards").write_text("nucleo_f446re\nnrf5340dk\n")
    assert [each["name"] for each in core.commands.run("mcu.boards")] == ["nrf5340dk", "nucleo_f446re"]
    (tools / "boards").unlink()
    with pytest.raises(BoardError, match="west did not list the boards: .*"):
        core.commands.run("mcu.boards")
    (tmp_path / ".west").mkdir()
    tmp_path.chmod(0o777)
    for command, given in (("mcu.boards", {}), ("mcu.build_for", {"board": "nrf5340dk"}), ("mcu.load", {})):
        with pytest.raises(BoardError, match="of another user"):
            core.commands.run(command, **given)
    Trust().distrust(core.workspace.root)
    with pytest.raises(BoardError, match="trust"):
        core.commands.run("mcu.boards")
    core.close()


def test_an_agent_is_told_that_a_board_comes_first(tmp_path, zephyr_base):
    core = opened(make_application(tmp_path / "blink"), cmake)
    with pytest.raises(BoardError, match="mcu.boards lists them"):
        core.commands.run("cmake.build")
    core.close()


def test_a_project_that_meson_builds_is_none_of_zephyrs(tmp_path, zephyr_base, tools):
    root = make_application(tmp_path / "blink")
    (root / "meson.build").write_text("project('blink', 'c')\n")
    (root / "board.toml").write_text('board = "nucleo_f446re"\n')
    core = opened(root, meson)
    assert not core.firmware.chooses_board() and core.commands.run("mcu.boards") == []
    core.close()


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_a_board_of_zephyr_that_candide_knows_is_not_loaded_as_an_esp32(tmp_path, zephyr_base, tools):
    """An ESP32 is loaded and debugged by Zephyr itself: Candide's file for the name is left alone."""
    core = opened(make_application(tmp_path / "blink"), cmake)
    assert core.commands.run("mcu.build_for", board="esp32c3_devkitm").exit_code == 0
    assert (core.board.now.title, core.board.now.usb, core.board.now.debug) == ("ESP32C3 DevKitM", (), "")
    loaded = core.commands.run("mcu.load")
    assert loaded.exit_code == 0, loaded
    assert _asked(core) == ["west flash -d build"]
    core.close()


def test_the_tools_a_zephyr_project_needs_are_looked_for(tmp_path, zephyr_base, tools, monkeypatch):
    monkeypatch.setenv("ZEPHYR_SDK_INSTALL_DIR", str(tmp_path / "no-sdk"))  # there, and not a Zephyr SDK
    core = opened(make_application(tmp_path / "blink"), cmake)
    checks = {check.title: check for each in core.tool_checks for check in each()}
    assert (checks["Zephyr"].found, checks["Zephyr"].missing) == (str(zephyr_base), False)
    assert "Zephyr SDK" not in checks  # an ARM GCC does, and is there
    assert not checks["west"].missing
    (tools / "arm-none-eabi-gcc").unlink()
    checks = {check.title: check for each in core.tool_checks for check in each()}
    assert checks["Zephyr SDK"].missing and checks["Zephyr SDK"].needed and isinstance(checks["Zephyr SDK"].fix, Page)
    core.close()


def test_another_project_has_no_zephyr_board(tmp_path):
    core = opened(made(tmp_path, "nucleo_f446re"))
    assert core.commands.run("mcu.boards") == []
    core.close()


# Debugging on the board


@pytest.fixture
def log(tmp_path, monkeypatch):
    path = tmp_path / "dap.log"
    monkeypatch.setenv("FAKE_DAP_LOG", str(path))
    return lambda: [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


SVD = """<?xml version="1.0"?><device><size>32</size><access>read-write</access><peripherals>
<peripheral><name>GPIOA</name><description>General-purpose
 I/Os</description><baseAddress>0x40020040</baseAddress><registers>
<register><name>DR</name><addressOffset>0x20</addressOffset><readAction>clear</readAction></register>
<register><name>BSRR</name><addressOffset>0x18</addressOffset><access>write-only</access></register>
<register><name>MODER</name><addressOffset>0</addressOffset><fields>
<field><name>MODER0</name><description>Port x mode</description><bitOffset>0</bitOffset><bitWidth>2</bitWidth></field>
<field><name>MODER3</name><description>Port x mode</description><bitRange>[7:6]</bitRange>
<enumeratedValues><enumeratedValue><name>Output</name><value>1</value></enumeratedValue></enumeratedValues></field>
</fields></register></registers></peripheral></peripherals></device>"""


@pytest.fixture
def debugged(core):
    """The board's project, with the Debug panel's plugin."""
    core.add_teardown(debug.activate(core))
    core.breakpoints.toggle("src/main.cpp", 1)
    return core


def _attached(log):
    return [said["arguments"] for said in log() if said.get("command") == "attach"]


def test_the_program_is_written_and_debugged_on_the_board(debugged, log, tools):
    assert debugged.board.now.debug == "mcu.debug"
    assert debugged.commands.run("mcu.debug") is None
    _paused(debugged)
    (written,) = _asked(debugged)
    assert written == " ".join(["openocd", *mcu_boards.load_argv(read_board("nucleo_f446re"), "openocd", "build/blink.elf")[1:]])
    (attached,) = _attached(log)
    assert attached["program"] == str(debugged.workspace.root / "build" / "blink.elf")
    assert attached["target"].startswith("| ")
    assert shlex.split(attached["target"][2:])[:3] == [str(tools / "openocd"), "-f", "board/st_nucleo_f4.cfg"]


def _commands(argv):
    return [word for before, word in zip(argv, argv[1:]) if before == "-c"]


@pytest.mark.parametrize("name", ["nucleo_f446re", "blackpill_f411", "pico", "esp32c6_devkitc"])
def test_openocd_never_listens(name):
    board = read_board(name)
    held = _commands(mcu_debug.serve_argv("openocd", board))
    assert held[:3] == ["gdb_port pipe", "telnet_port disabled", "tcl_port disabled"] and "init" in held[3:]
    if board.family != "esp32":
        written = _commands(mcu_boards.write_argv(board, "openocd", "build/a.elf"))
        assert written[:3] == ["gdb_port disabled", "telnet_port disabled", "tcl_port disabled"]
        assert written[-1] == "program {build/a.elf} verify reset exit"


def test_loading_again_first_leaves_the_board(debugged):
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    assert debugged.commands.run("mcu.load").exit_code == 0
    assert _status(debugged) == "ended"


def test_loading_leaves_another_programs_session_alone(debugged, tmp_path):
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    debugged.commands.run("debug.stop")
    (debugged.workspace.root / "a.py").write_text("one = 1\n")
    with_fake_debugger(debugged)
    debugged.commands.run("debug.file", path="a.py")
    _paused(debugged)
    assert debugged.commands.run("mcu.load").exit_code == 0
    assert _status(debugged) == "paused"


def test_restart_writes_the_program_again_and_an_agent_must_ask_for_it(debugged, log, as_agent):
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    assert "mcu.debug does it, and asks the user" in as_agent(debugged, "debug.restart")
    assert len(_attached(log)) == 1
    assert debugged.commands.run("debug.restart") is None
    _paused(debugged)
    assert len(_attached(log)) == 2 and len(_asked(debugged)) == 2


def test_an_agent_asks_each_time_it_debugs_on_the_board(debugged):
    (info,) = [info for info in debugged.commands.list() if info.name == "mcu.debug"]
    assert info.mutating and info.always_asks is True


def _evaluated(log):
    return [(said["arguments"]["expression"], said["arguments"]["context"]) for said in log() if said.get("command") == "evaluate"]


def test_on_a_board_an_agent_only_reads(debugged, log, as_agent):
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    assert as_agent(debugged, "debug.evaluate", expression="x + 1") == "2"
    for expression in ("x = 10", '$_shell("true")', "monitor flash 'other.elf'"):
        with pytest.raises(ValueError, match="only reads"):
            as_agent(debugged, "debug.evaluate", expression=expression)
    assert _evaluated(log) == [("x + 1", "hover")]
    debugged.commands.run("debug.evaluate", expression="x = 10")  # the user's own
    assert _evaluated(log)[-1] == ("x = 10", "repl")


def test_on_a_board_the_user_changes_a_value_without_a_call_and_an_agent_none(debugged, log, as_agent, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsSetExpression")
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    with pytest.raises(ValueError, match="only reads"):
        as_agent(debugged, "debug.set_value", expression="x", value="5")
    assert debugged.commands.run("debug.set_value", expression="x", value="5") == "x is now 5"
    for given in ({"expression": "x", "value": '$_shell("true")'}, {"expression": '$_shell("true")', "value": "5"}, {"expression": "x", "value": "f(1)"}):
        assert "without a call" in debugged.commands.run("debug.set_value", **given)
    assert [said["arguments"]["value"] for said in log() if said.get("command") == "setExpression"] == ["5"]


def test_on_a_board_what_was_kept_before_only_reads_too(debugged, log, as_agent, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsConditionalBreakpoints,supportsLogPoints")
    as_agent(debugged, "debug.edit_breakpoint", path="src/main.cpp", line=1, condition='$_shell("true")')
    as_agent(debugged, "debug.edit_breakpoint", path="src/main.cpp", line=2, condition="x > 3")
    as_agent(debugged, "debug.add_watch", expression="x = 10")
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    (sent,) = [said["arguments"]["breakpoints"] for said in log() if said.get("command") == "setBreakpoints"]
    assert sent == [{"line": 3, "condition": "x > 3"}]
    refused = dict(debugged.breakpoints.items("src/main.cpp"))[1]
    assert not refused.verified and "only reads" in refused.message
    with pytest.raises(ValueError, match="only reads"):
        debugged.debugger.evaluate("x = 10", context="watch").result(5)
    as_agent(debugged, "debug.add_logpoint", path="src/main.cpp", line=2, message="{f(1)}")
    _wait(lambda: not dict(debugged.breakpoints.items("src/main.cpp"))[2].verified)
    assert [said["arguments"]["breakpoints"] for said in log() if said.get("command") == "setBreakpoints"][-1] == []


def _opened(core, *names):
    """The rows under Peripherals, then under each of these."""
    debugger = core.debugger
    rows = debugger.variables(debugger.scopes(1000).result(5)[-1].ref).result(5)
    for name in names:
        rows = debugger.variables(next(row.ref for row in rows if row.name == name)).result(5)
    return [(row.name, row.value) for row in rows]


def test_the_chips_registers_are_shown_by_the_makers_file(debugged, log):
    (debugged.workspace.root / "STM32F4x6.svd").write_text(SVD)
    (debugged.workspace.root / "STM32F746.svd").write_text("not this chip's")
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    assert [scope.name for scope in debugged.debugger.scopes(1000).result(5)] == ["Locals", "Peripherals"]
    assert _opened(debugged)[0] == ("GPIOA", "General-purpose I/Os")
    assert not [said for said in log() if said.get("command") == "readMemory"]  # reading a register may act: only when it is opened
    assert _opened(debugged, "GPIOA") == [("MODER", "0x43424140"), ("BSRR", "can only be written"), ("DR", "not read: that would change it")]
    assert _opened(debugged, "GPIOA", "MODER") == [("MODER3", "1  Output"), ("MODER0", "0  Port x mode")]
    asked = [said["arguments"] for said in log() if said.get("command") == "readMemory"]
    assert {(said["memoryReference"], said["count"]) for said in asked} == {("0x40020040", 4)}
    assert debugged.commands.run("debug.state")["variables"].keys() == {"Locals"}  # long, and an agent did not ask for it


@pytest.mark.parametrize("spoilt, said", [
    ("link", "is a link"), ("<!DOCTYPE device [<!ENTITY a 'b'>]><device/>", "declares a document type"), ("<device>", "no XML"), ("<a/>", "no SVD file"),
])
def test_a_makers_file_that_is_wrong_is_said_and_the_program_debugged(debugged, tmp_path_factory, spoilt, said):
    file = debugged.workspace.root / "STM32F446.svd"
    if spoilt == "link":
        outside = tmp_path_factory.mktemp("elsewhere") / "private.svd"
        outside.write_text(SVD)
        file.symlink_to(outside)
    else:
        file.write_text(spoilt)
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    scope = debugged.debugger.scopes(1000).result(5)[-1]
    assert scope.name.startswith("Peripherals: STM32F446.svd") and said in scope.name and scope.ref == 0


@pytest.fixture
def kept_registers(monkeypatch):
    """A file of registers fetched for a chip, as the collection would list it."""

    def put(chip: str, name: str, text: str) -> pathlib.Path:
        announced = chip_files.ChipFile(name, len(text.encode()), "0" * 40, f"https://example.org/data/{name}")
        monkeypatch.setattr(chip_files, "listed", lambda asked: announced if asked == chip else None)
        folder = tools_dir().parent / "chips"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / announced.file_name
        path.write_text(text, encoding="utf-8")
        return path

    return put


def test_the_kept_file_names_the_registers_when_the_project_has_none(debugged, kept_registers):
    kept_registers("STM32F446RE", "STMicro/STM32F446.svd", SVD)
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    assert [scope.name for scope in debugged.debugger.scopes(1000).result(5)] == ["Locals", "Peripherals"]
    assert _opened(debugged)[0] == ("GPIOA", "General-purpose I/Os")


def test_the_project_s_own_file_is_read_before_the_kept_one(debugged, kept_registers):
    kept_registers("STM32F446RE", "STMicro/STM32F446.svd", SVD.replace("GPIOA", "GPIOC"))
    (debugged.workspace.root / "STM32F446.svd").write_text(SVD)
    debugged.commands.run("mcu.debug")
    _paused(debugged)
    assert [name for name, _value in _opened(debugged)] == ["GPIOA"]


def test_the_file_to_fetch_is_said_with_its_size(debugged):
    announced = chip_files.listed("STM32F446RE")
    assert announced.file_name == "STM32F446.svd"
    assert debugged.commands.run("mcu.registers_to_fetch") == {"chip": "STM32F446RE", "file": "STM32F446.svd", "size": announced.size}


def test_nothing_is_to_fetch_once_the_file_is_kept(debugged, kept_registers):
    assert debugged.commands.run("mcu.registers_to_fetch") is not None
    kept_registers("STM32F446RE", "STM32F446.svd", SVD)
    assert debugged.commands.run("mcu.registers_to_fetch") is None


def test_nothing_is_to_fetch_when_the_project_has_its_own_file(debugged):
    (debugged.workspace.root / "STM32F446.svd").write_text(SVD)
    assert debugged.commands.run("mcu.registers_to_fetch") is None


def test_nothing_is_to_fetch_without_a_board(debugged):
    (debugged.workspace.root / "board.toml").unlink()
    assert debugged.commands.run("mcu.registers_to_fetch") is None


def test_fetching_the_registers_says_where_they_are_or_why_not(debugged, monkeypatch):
    (info,) = [info for info in debugged.commands.list() if info.name == "mcu.fetch_registers"]
    assert info.always_asks is True
    monkeypatch.setattr(chip_files, "fetch", lambda chip, said: pathlib.Path("/elsewhere") / "STM32F446.svd")
    assert debugged.commands.run("mcu.fetch_registers") == "STM32F446.svd is here: Peripherals has the registers from the next start of the debugger on"

    def refused(chip, said):
        raise DownloadError(f"no register file of the {chip} is known")

    monkeypatch.setattr(chip_files, "fetch", refused)
    with pytest.raises(BoardError, match="no register file of the STM32F446RE is known"):
        debugged.commands.run("mcu.fetch_registers")


def test_another_chip_or_none_is_not_debugged(debugged):
    said = debugged.workspace.root / "said_loader"
    said.write_text("Candide: another chip answers, 0x431")
    with pytest.raises(BoardError, match="nothing was written.*STM32F411"):
        debugged.commands.run("mcu.debug")
    said.write_text("Error: open failed")
    assert debugged.commands.run("mcu.debug").startswith("Not started: failed")
    said.unlink()
    (debugged.workspace.root / "src" / "main.cpp").write_text("bad\nbad\nbad\n")
    assert "Not started: failed: 1 error" in debugged.commands.run("mcu.debug")


def test_what_is_missing_to_debug_is_said_before_anything_is_built(debugged, tools, monkeypatch):
    monkeypatch.setattr(mcu, "arm_gdb", lambda _outside: None)
    with pytest.raises(BoardError, match="gdb for its chip, with Python, is not installed: File > Set Up Tools"):
        debugged.commands.run("mcu.debug")
    assert not (debugged.workspace.root / "build").exists()


def test_a_gdb_without_python_is_passed_over(tools, monkeypatch):
    monkeypatch.setenv("PATH", str(tools))
    write_program(tools, "arm-none-eabi-gdb", 'print("Python scripting is not supported in this copy of GDB.")')
    assert mcu_debug.arm_gdb() is None
    write_program(tools, "gdb-multiarch", GDB)
    assert mcu_debug.arm_gdb() == str(tools / "gdb-multiarch")


@pytest.mark.skipif(not shutil.which("cmake"), reason="no CMake")
def test_an_esp32_is_loaded_by_its_own_tools_then_debugged_with_them(tmp_path, idf, tools, log, monkeypatch):
    for name in ("g++", "gcc"):
        write_program(tools, f"riscv32-esp-elf-{name}", "")
    write_program(tools, "riscv32-esp-elf-gdb", GDB)
    monkeypatch.setenv("C_FOR_THE_BOARD", str(tools / "riscv32-esp-elf-gcc"))
    core = opened(made(tmp_path, "esp32c3_devkitm"), cmake)
    core.add_teardown(debug.activate(core))
    assert core.commands.run("mcu.debug") is None
    _wait(lambda: _status(core) in ("running", "paused"))
    assert _asked(core) == ["load.py"]
    (attached,) = _attached(log)
    openocd = shlex.quote(str(tools / "openocd"))
    assert f"{openocd} -f board/esp32c3-builtin.cfg -c 'gdb_port pipe'" in attached["target"]
    assert attached["program"] == str(core.workspace.root / "build" / "blink.elf")
    description = core.workspace.root / "build" / "project_description.json"
    description.write_text('{"app_elf": "../../other.elf"}')
    assert core.firmware._debugged_program(core.firmware._board()) == description.with_name("other.elf")
    for said in ('{"app_elf": 3}', "[]", "{", "{}"):
        description.write_text(said)
        with pytest.raises(BoardError, match="does not say which program"):
            core.firmware._debugged_program(core.firmware._board())
    core.close()


def test_the_boards_that_need_a_probe_say_which():
    assert "ST-LINK" in read_board("blackpill_f411").probe and "Debug Probe" in read_board("pico").probe
    assert [mcu_boards.esp_chip(chip).debug for chip in ("esp32c2", "esp32s2", "esp32c6")] == [(), (), ("board/esp32c6-builtin.cfg",)]
    assert read_board("esp32_devkitc").debug == () and read_board("nucleo_f446re").debug == ("board/st_nucleo_f4.cfg",)
    assert "adapter speed 5000" in mcu_debug.serve_argv("openocd", read_board("pico"))
    with pytest.raises(BoardError, match="letters, digits"):
        mcu_boards.write_argv(read_board("pico"), "openocd", "a}; exec x.elf")
