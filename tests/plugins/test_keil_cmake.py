"""The files Candide writes for a project of Keil µVision: the CMakeLists.txt of the project, and what GCC needs beside it."""

import shutil
import subprocess
from collections.abc import Collection, Iterable

import pytest

from candide.core.core import open_workspace
from candide.plugins.keil import KeilProject
from candide.plugins.keil_cmake import keil_files
from candide.plugins.keil_support import OLD_CORE, PRINTF, WORDS
from plugins.keil_help import STARTUP, file, group, read, uvprojx


def files_of(
    project: KeilProject,
    texts: dict[str, str] | None = None,
    there: Iterable[str] = (),
    listing: dict[str, Collection[str]] | None = None,
    top: str = ".",
) -> dict[str, str]:
    """What Candide writes for the project, given the texts it reads, the paths it has and the names its folders have."""
    present = set(there)
    return keil_files(
        project,
        (texts or {}).get,
        present.__contains__,
        lambda folder: (listing or {}).get(folder, ()),
        top,
    )


def _lists(project: KeilProject, **said) -> str:
    return files_of(project, **said)["CMakeLists.txt"]


def _one_source(name: str = "main.c", folder: str = "Core") -> KeilProject:
    """A project whose only source is a C file of a folder, and that has nothing else."""
    return read(uvprojx(groups=[group("Core", [file(name, "1", f"..\\{folder}\\{name}")])]), (f"{folder}/{name}",))


def test_the_files_the_project_is_built_with():
    project = read(
        uvprojx(groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c"), file("startup.s", "2", "..\\Core\\startup.s")])]),
        ("Core/main.c", "Core/startup.s"),
    )
    files = files_of(project, {"Core/startup.s": STARTUP})
    assert sorted(files) == ["CMakeLists.txt", "cmake/STM32F103C8_FLASH.ld", "cmake/gcc-arm-none-eabi.cmake", "cmake/keil.h", "cmake/startup.s"]
    assert files["cmake/keil.h"] == WORDS
    assert "Reset_Handler" in files["cmake/startup.s"]
    assert "ORIGIN = 0x08000000, LENGTH = 0x10000" in files["cmake/STM32F103C8_FLASH.ld"]
    assert "ORIGIN = 0x20000000, LENGTH = 0x5000" in files["cmake/STM32F103C8_FLASH.ld"]


def test_the_first_line_names_the_project_it_was_written_from():
    project = read(uvprojx(groups=[group("Core", [file("startup.s", "2", "..\\Core\\startup.s")])]), ("Core/startup.s",))
    lines = _lists(project, texts={"Core/startup.s": STARTUP}).splitlines()
    assert lines[:2] == [
        "# Written by Candide from the project of Keil uVision (blinky.uvprojx).",
        "# It is yours to change: Candide does not write it again.",
    ]
    assert lines[2:4] == ["", "cmake_minimum_required(VERSION 3.22)"]
    assert "project(blinky C ASM)" in lines
    assert 'set(CMAKE_C_FLAGS_DEBUG "-Og -g3")' in lines
    assert 'set(CMAKE_C_FLAGS_RELEASE "-Os")' in lines
    assert "target_compile_options(blinky PRIVATE" in lines
    assert "target_link_options(blinky PRIVATE" in lines
    assert "    -Wl,-Map=blinky.map)" in lines
    assert '    LINK_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/cmake/STM32F103C8_FLASH.ld")' in lines


def test_the_sources_are_the_files_the_project_names():
    files = files_of(_one_source())
    assert "\n    Core/main.c)" in files["CMakeLists.txt"]
    assert "add_executable(blinky ${SOURCES})" in files["CMakeLists.txt"]


def test_the_paths_are_those_of_the_folder_the_lists_go_in():
    project = read(uvprojx(groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c")])], includes="..\\Core\\Inc"), ("Core/main.c", "Core/Inc"))
    lists = _lists(project, top="Core")
    assert "\n    main.c)" in lists and "\n    Inc)" in lists


def test_a_project_written_in_cpp_builds_cxx_too():
    project = read(uvprojx(groups=[group("Core", [file("app.cpp", "8", "..\\Core\\app.cpp")])]), ("Core/app.cpp",))
    lists = _lists(project)
    assert "project(blinky C CXX ASM)" in lists
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-std=gnu++14>"' in lists
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-fno-exceptions>"' in lists


def test_the_startup_is_taken_apart_for_gcc():
    project = read(uvprojx(groups=[group("Core", [file("startup.s", "2", "..\\Core\\startup.s")])]), ("Core/startup.s",))
    files = files_of(project, {"Core/startup.s": STARTUP})
    assert "cmake/startup.s" in files["CMakeLists.txt"]
    assert "Core/startup.s" not in files["CMakeLists.txt"]
    assert "bl SystemInit" in files["cmake/startup.s"]


def test_another_file_of_arms_assembler_is_left_out_and_said():
    project = read(
        uvprojx(groups=[group("Core", [file("startup.s", "2", "..\\Core\\startup.s"), file("vectors.s", "2", "..\\Core\\vectors.s")])]),
        ("Core/startup.s", "Core/vectors.s"),
    )
    text = _lists(project, texts={"Core/startup.s": STARTUP, "Core/vectors.s": STARTUP.replace("__Vectors", "__Elsewhere")})
    assert "#   Core/vectors.s is in the language of ARM's assembler, which GCC does not read: it is left out" in text
    assert "Core/vectors.s)" not in text


def test_a_project_without_a_startup_says_the_table_cannot_be_made():
    files = files_of(_one_source())
    assert "cmake/startup.s" not in files
    assert "#   No startup file was found: the program has no table of interrupts" in files["CMakeLists.txt"]
    assert "ENTRY(Reset_Handler)" in files["cmake/STM32F103C8_FLASH.ld"]


def test_the_printf_of_the_project_is_reached_by_gccs_library():
    files = files_of(_one_source("usart.c"), {"Core/usart.c": "int fputc(int c, FILE* stream)\n{\n  return c;\n}\n"})
    assert files["cmake/printf.c"] == PRINTF
    assert "cmake/printf.c)" in files["CMakeLists.txt"]


def test_a_project_that_writes_the_system_calls_itself_gets_no_printf():
    text = "int fputc(int c, FILE* stream) { return c; }\nint _write(int file, char* text, int size) { return size; }\n"
    files = files_of(_one_source("usart.c"), {"Core/usart.c": text})
    assert "cmake/printf.c" not in files


def test_the_old_core_cm3_is_replaced():
    old = (
        "__ASM uint32_t __strexb(uint32_t value, uint8_t *addr)\n"
        "{\n"
        "  uint32_t result;\n"
        '  __ASM volatile ("strexb %0, %2, [%1]" : "=r" (result) : "r" (addr), "r" (value));\n'
        "  return result;\n"
        "}\n"
    )
    project = read(uvprojx(groups=[group("CMSIS", [file("core_cm3.c", "1", "..\\CMSIS\\core_cm3.c")])]), ("CMSIS/core_cm3.c",))
    files = files_of(project, {"CMSIS/core_cm3.c": old})
    assert files["cmake/core_cm3.c"] == OLD_CORE
    assert "CMSIS/core_cm3.c)" not in files["CMakeLists.txt"]
    assert "#   core_cm3.c is replaced by cmake/core_cm3.c: GCC refuses that version of it" in files["CMakeLists.txt"]


def test_a_core_cm3_that_gcc_reads_is_kept():
    project = read(uvprojx(groups=[group("CMSIS", [file("core_cm3.c", "1", "..\\CMSIS\\core_cm3.c")])]), ("CMSIS/core_cm3.c",))
    files = files_of(project, {"CMSIS/core_cm3.c": "#include <stdint.h>\n"})
    assert "cmake/core_cm3.c" not in files and "\n    CMSIS/core_cm3.c)" in files["CMakeLists.txt"]


def _freertos() -> KeilProject:
    return read(
        uvprojx(
            groups=[group("RTOS", [file("port.c", "1", "..\\FreeRTOS\\portable\\RVDS\\ARM_CM4F\\port.c")])],
            includes="..\\FreeRTOS\\portable\\RVDS\\ARM_CM4F",
        ),
        ("FreeRTOS/portable/RVDS/ARM_CM4F", "FreeRTOS/portable/RVDS/ARM_CM4F/port.c"),
    )


def test_the_port_of_freertos_is_the_one_of_gcc():
    lists = _lists(_freertos(), there=("FreeRTOS/portable/GCC/ARM_CM4F/port.c",))
    assert "\n    FreeRTOS/portable/GCC/ARM_CM4F/port.c)" in lists
    assert "\n    FreeRTOS/portable/GCC/ARM_CM4F)" in lists
    assert "RVDS" not in lists


def test_a_project_without_the_port_of_gcc_is_told_so():
    lists = _lists(_freertos())
    assert "#   FreeRTOS's port is the one for ARM's compiler, which GCC does not compile: the one for GCC goes to FreeRTOS/portable/GCC/ARM_CM4F/port.c" in lists


def test_only_the_port_itself_is_changed_for_the_one_of_gcc():
    here = "FreeRTOS/portable/RVDS/ARM_CM4F"
    project = read(
        uvprojx(groups=[group("RTOS", [file("port.c", "1", f"..\\{here}/port.c"), file("more.c", "1", f"..\\{here}/more.c")])]),
        (f"{here}/port.c", f"{here}/more.c", "FreeRTOS/portable/GCC/ARM_CM4F/port.c"),
    )
    lists = _lists(project, there=("FreeRTOS/portable/GCC/ARM_CM4F/port.c",))
    assert f"    {here}/more.c" in lists and "    FreeRTOS/portable/GCC/ARM_CM4F/port.c" in lists


def test_a_reset_that_does_more_is_said():
    more = STARTUP.replace("                LDR     R0, =SystemInit\n", "                LDR     R0, =BoardInit ; the clock\n                BLX     R0\n                LDR     R0, =SystemInit\n")
    lists = _lists(read(uvprojx(groups=[group("Core", [file("startup.s", "2", "..\\Core\\startup.s")])]), ("Core/startup.s",)), texts={"Core/startup.s": more})
    assert "#   Core/startup.s does more before main than cmake/startup.s: LDR R0, =BoardInit\n" in lists


def test_a_header_whose_path_would_end_the_include_gets_no_file():
    folder = 'Inc"\n#error x'
    project = read(uvprojx(groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c")])], includes=f"..\\{folder.replace(chr(34), '&quot;')}"), ("Core/main.c", folder))
    files = files_of(project, texts={"Core/main.c": '#include "LED.h"\n'}, listing={folder: ("led.h",), "": (folder,), "Core": ("main.c",)})
    assert not [name for name in files if name.startswith("cmake/names")]


def test_a_function_in_arms_assembly_is_said_with_its_place():
    project = _one_source("sys.c", "SYS")
    text = "int before;\n\nstatic __asm void wait(uint32_t ticks)\n{\n  nop\n}\n"
    lists = _lists(project, texts={"SYS/sys.c": text})
    assert "#   SYS/sys.c:3 is a function in ARM's assembly, which GCC writes otherwise: it will not compile" in lists


@pytest.mark.parametrize(("body", "instead"), [
    ("{\n    MSR MSP, r0 \t\t\t//set Main Stack value\n    BX r14\n}", 'for GCC, write __attribute__((naked)) void MSR_MSP(u32 addr) { __asm volatile("MSR MSP, r0; BX r14"); }'),
    ("{\n\tPRESERVE8\n\n\tmrs r0, basepri /* it */\n\tbx r14\n}", 'for GCC, write __attribute__((naked)) void MSR_MSP(u32 addr) { __asm volatile("mrs r0, basepri; bx r14"); }'),
    ("{\n\tldr r0, =0xE000ED08\n\tbx r14\n}", "which GCC writes otherwise: it will not compile"),
    ("{\n\tnop\n", "which GCC writes otherwise: it will not compile"),
])  # fmt: skip
def test_a_small_function_in_arms_assembly_is_said_in_the_words_of_gcc(body, instead):
    lists = _lists(_one_source("sys.c", "SYS"), texts={"SYS/sys.c": f"__asm void MSR_MSP(u32 addr) \n{body}\nint after;\n"})
    assert f"#   SYS/sys.c:1 is a function in ARM's assembly, {instead}\n" in lists


@pytest.mark.parametrize(("names", "said"), [(("cmsis_armcc.h", "core_cm4.h"), True), (("cmsis_armcc.h", "cmsis_gcc.h"), False), (("core_cm3.h",), False)])
def test_a_cmsis_without_the_header_of_gcc_is_told(names, said):
    project = read(uvprojx(includes="..\\CMSIS"), ("CMSIS",))
    assert ("cmsis_gcc.h is not in the project" in _lists(project, listing={"CMSIS": names})) is said


def _with_a_header(text: str, listing: dict[str, Collection[str]]) -> dict[str, str]:
    project = read(
        uvprojx(groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c")])], includes="..\\Core\\Inc"),
        ("Core/main.c", "Core/Inc"),
    )
    return files_of(project, {"Core/main.c": text}, listing=listing)


def test_a_header_of_another_case_is_given_a_name_of_its_own():
    files = _with_a_header('#include "LED.h"\n\nint main(void) { return 0; }\n', {"Core/Inc": ("led.h",), "Core": ("main.c",)})
    assert files["cmake/names/LED.h"] == '#include "../../Core/Inc/led.h"\n'
    assert "target_include_directories(blinky PRIVATE\n    Core/Inc\n    cmake/names)" in files["CMakeLists.txt"]


def test_a_header_whose_case_is_right_is_left_alone():
    files = _with_a_header('#include "led.h"\n', {"Core/Inc": ("led.h",)})
    assert "cmake/names" not in files


def test_a_header_the_project_does_not_have_is_left_alone():
    files = _with_a_header('#include <stdio.h>\n#include "nowhere.h"\n', {"Core/Inc": (), "Core": ("main.c",)})
    assert "cmake/names" not in files


def test_a_header_of_an_included_folder_is_read_too():
    project = read(uvprojx(groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c")])], includes="..\\Core\\Inc"), ("Core/main.c", "Core/Inc"))
    files = files_of(
        project, {"Core/main.c": "", "Core/Inc/board.h": '#include "CFG.h"\n'}, listing={"Core/Inc": ("board.h", "cfg.h")}
    )
    assert files["cmake/names/CFG.h"] == '#include "../../Core/Inc/cfg.h"\n'


def test_each_way_a_header_is_written_gets_its_file():
    """Linux tells them apart."""
    project = read(
        uvprojx(groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c"), file("led.c", "1", "..\\Core\\led.c")])], includes="..\\Core\\Inc"),
        ("Core/main.c", "Core/led.c", "Core/Inc"),
    )
    files = files_of(project, {"Core/main.c": '#include "LED.h"\n', "Core/led.c": '#include "Led.h"\n'}, listing={"Core/Inc": ("led.h",)})
    assert [name for name in files if name.startswith("cmake/names/")] == ["cmake/names/LED.h", "cmake/names/Led.h"]


def test_the_name_of_the_file_adds_no_line():
    project = read(uvprojx())
    lists = keil_files(project, lambda _path: None, lambda _path: False, lambda _folder: (), ".", "a.uvprojx\nexecute_process(COMMAND x)")["CMakeLists.txt"]
    assert lists.splitlines()[0] == "# Written by Candide from the project of Keil uVision (a.uvprojx execute_process(COMMAND x))."


def test_a_define_cmake_cannot_take_is_left_out_and_said():
    lists = _lists(read(uvprojx(defines="GOOD=1,$&lt;TARGET_FILE:x&gt;")))
    assert "#   The define $<TARGET_FILE:x> is left out: CMake cannot take it" in lists
    assert "\n    GOOD=1" in lists


def test_the_defines_and_the_folders_of_the_project():
    project = read(uvprojx(defines="USE_HAL_DRIVER", includes="..\\Core\\Inc"), ("Core/Inc",))
    lists = _lists(project)
    assert "target_compile_definitions(blinky PRIVATE\n    USE_HAL_DRIVER\n    STM32F10X_MD)" in lists
    assert "target_include_directories(blinky PRIVATE\n    Core/Inc)" in lists


def _tiny_project(root) -> None:
    """A project of three files: a startup in ARM's assembler, a main.c that includes a header of another case and writes through fputc,
    and the header itself."""
    (root / "Core").mkdir(parents=True, exist_ok=True)
    (root / "MDK-ARM").mkdir()
    (root / "Core/led.h").write_text("#define LED_PIN 1U\n")
    (root / "Core/main.c").write_text(
        '#include <stdint.h>\n#include <stdio.h>\n#include "LED.h"\n\n'
        "int fputc(int c, FILE* stream)\n{\n  (void)stream;\n  return c;\n}\n\n"
        "int main(void)\n{\n  while (1)\n  {\n    fputc((int)LED_PIN, stdout);\n  }\n}\n"
    )
    (root / "Core/startup.s").write_text(
        "Stack_Size      EQU     0x400\n\n"
        "                AREA    RESET, DATA, READONLY\n"
        "__Vectors       DCD     __initial_sp\n"
        "                DCD     Reset_Handler\n"
        "__Vectors_End\n\n"
        "                AREA    |.text|, CODE, READONLY\n"
        "Reset_Handler   PROC\n"
        "                EXPORT  Reset_Handler             [WEAK]\n"
        "                IMPORT  __main\n"
        "                LDR     R0, =__main\n"
        "                BLX     R0\n"
        "                ENDP\n"
        "                ALIGN\n"
        "                END\n"
    )
    (root / "MDK-ARM/blinky.uvprojx").write_text(
        uvprojx(
            groups=[group("Core", [file("main.c", "1", "..\\Core\\main.c"), file("startup.s", "2", "..\\Core\\startup.s")])],
            includes="..\\Core",
        )
    )


@pytest.mark.skipif(
    not all(shutil.which(one) for one in ("cmake", "ninja", "arm-none-eabi-gcc")), reason="no cmake, ninja and arm-none-eabi-gcc"
)
def test_the_files_build_a_tiny_program(tmp_path):
    """A startup in ARM's assembler, a header of another case and fputc: the text Candide writes builds, and the .elf is there."""
    _tiny_project(tmp_path)
    core = open_workspace(tmp_path)
    try:
        said = core.commands.run("keil.write_cmake", project="MDK-ARM/blinky.uvprojx")
        assert said.startswith("CMakeLists.txt, ")
        assert (tmp_path / "CMakeLists.txt").is_file()
        configured = subprocess.run(["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build"), "-G", "Ninja"], capture_output=True, text=True)
        assert configured.returncode == 0, configured.stderr
        built = subprocess.run(["cmake", "--build", str(tmp_path / "build")], capture_output=True, text=True)
        assert built.returncode == 0, built.stderr
        assert (tmp_path / "build" / "blinky.elf").is_file()
    finally:
        core.close()


def test_the_first_lines_name_what_is_left_out():
    project = read(uvprojx(others=("Debug",), scatter="board.sct"))
    lists = _lists(project)
    assert lists.splitlines()[2:6] == [
        "#",
        "# To check:",
        "#   The other targets are left out: Debug",
        "#   The scatter file board.sct is not read: the memories the chip has are used",
    ]
