"""The two files Candide writes for a project of STM32CubeIDE: the CMakeLists.txt that builds it, and the toolchain
of the board's compiler."""

import shutil
import subprocess

import pytest

from candide.plugins.cube_cmake import cmake_files
from candide.plugins.cube_ide import Compiler, CubeProject, Linker, Settings, Sources
from plugins.test_cube_ide import configuration, cproject, option, project_file, read, tool


def project(**said) -> CubeProject:
    """A project of an STM32F407VGT in C, with the source folder Core, unless said otherwise."""
    fields = dict(
        name="firmware",
        chip="STM32F407VGTx",
        cpu="cortex-m4",
        fpu="fpv4-sp-d16",
        floatabi="hard",
        debug=Settings("Debug", c=Compiler(defines=("USE_HAL_DRIVER", "STM32F407xx"), includes=("Core/Inc",), standard="gnu11", level="o0")),
        sources=Sources(folders=("Core",)),
    )
    return CubeProject(**(fields | said))


def lists(**said) -> str:
    """The CMakeLists.txt of such a project."""
    return cmake_files(project(**said))["CMakeLists.txt"]


def test_the_two_files_and_their_name():
    files = cmake_files(project())
    assert sorted(files) == ["CMakeLists.txt", "cmake/gcc-arm-none-eabi.cmake"]


def test_the_lists_begin_with_what_a_reader_needs():
    lines = lists().splitlines()
    assert lines[:2] == [
        "# Written by Candide from the files of STM32CubeIDE (.cproject and .project).",
        "# It is yours to change: Candide does not write it again.",
    ]
    assert lines[2:10] == [
        "",
        "cmake_minimum_required(VERSION 3.22)",
        "if(NOT CMAKE_TOOLCHAIN_FILE)",
        "  set(CMAKE_TOOLCHAIN_FILE ${CMAKE_CURRENT_LIST_DIR}/cmake/gcc-arm-none-eabi.cmake)",
        "endif()",
        "if(NOT CMAKE_BUILD_TYPE)",
        "  set(CMAKE_BUILD_TYPE Debug)",
        "endif()",
    ]
    assert "project(firmware C ASM)" in lines


def test_what_was_left_out_is_a_comment():
    text = lists(unread=("The include folder C:/Users/me is on another computer", "The link x.c is left out"))
    assert text.splitlines()[2:6] == [
        "#",
        "# To check:",
        "#   The include folder C:/Users/me is on another computer",
        "#   The link x.c is left out",
    ]


def test_the_flags_of_each_configuration():
    release = Settings("Release", c=Compiler(level="os"), cxx=Compiler(level="ofast"))
    text = lists(release=release)
    assert 'set(CMAKE_C_FLAGS_DEBUG "-O0 -g3")' in text
    assert 'set(CMAKE_C_FLAGS_RELEASE "-Os")' in text
    assert "CMAKE_CXX_FLAGS" not in text


def test_the_flags_of_a_project_written_in_cpp():
    release = Settings("Release", c=Compiler(level="os"), cxx=Compiler(level="ofast"))
    text = lists(cpp=True, release=release)
    assert 'set(CMAKE_CXX_FLAGS_DEBUG "-O0 -g3")' in text
    assert 'set(CMAKE_CXX_FLAGS_RELEASE "-Ofast")' in text
    assert "project(firmware C CXX ASM)" in text


def test_the_sources_are_globbed_by_folder_and_by_ending():
    text = lists()
    assert "file(GLOB_RECURSE SOURCES RELATIVE ${CMAKE_CURRENT_LIST_DIR} CONFIGURE_DEPENDS\n    Core/*.c\n    Core/*.s\n    Core/*.S)" in text
    assert "*.cc" not in text


def test_a_project_written_in_cpp_globs_its_endings_too():
    text = lists(cpp=True)
    assert (
        "file(GLOB_RECURSE SOURCES RELATIVE ${CMAKE_CURRENT_LIST_DIR} CONFIGURE_DEPENDS\n    Core/*.c\n    Core/*.cc\n    Core/*.cpp\n    Core/*.cxx\n    Core/*.s\n    Core/*.S)"
        in text
    )


def test_the_whole_project_as_the_source_folder():
    assert "file(GLOB_RECURSE SOURCES RELATIVE ${CMAKE_CURRENT_LIST_DIR} CONFIGURE_DEPENDS\n    *.c\n    *.s\n    *.S)" in lists(
        sources=Sources(folders=("",))
    )


def test_the_linked_files_are_named_from_the_project_folder():
    text = lists(sources=Sources(folders=("Core",), files=("../../Drivers/x/hal.c",)))
    assert "\n    ../../Drivers/x/hal.c)" in text


def test_the_files_and_the_folders_taken_out():
    sources = Sources(folders=("Core",), excluded_files=("Core/a/b.c",), excluded_folders=("Core/backup", "Core/**/old", "a+b?"))
    lines = lists(sources=sources).splitlines()
    assert r'list(FILTER SOURCES EXCLUDE REGEX "^Core/backup/")' in lines
    assert r'list(FILTER SOURCES EXCLUDE REGEX "^Core/a/b\\.c\$")' in lines
    assert r'list(FILTER SOURCES EXCLUDE REGEX "^Core/.*/old/")' in lines
    assert r'list(FILTER SOURCES EXCLUDE REGEX "^a\\+b[^/]/")' in lines


def test_a_folder_that_reads_as_a_pattern_is_that_folder():
    text = lists(sources=Sources(folders=("a b", "c[1]")))
    assert '\n    "a b/*.c"\n' in text and '\n    "c[[]1]/*.c"\n' in text


def _compiler(name: str, value: str = "", values: tuple[str, ...] = ()) -> str:
    return cproject(configuration("Debug", tool("tool.c.compiler", option(f"tool.c.compiler.option.{name}", value, values))))


def _linker(name: str, value: str = "", values: tuple[str, ...] = ()) -> str:
    return cproject(configuration("Debug", tool("tool.c.linker", option(f"tool.c.linker.option.{name}", value, values))))


def _entry(name: str, excluding: str) -> str:
    return cproject(configuration("Debug", entries=f'<entry kind="sourcePath" name="{name}" excluding="{excluding}"/>'))


SAID = {
    "an include folder": lambda said: _compiler("includepaths", "", ("../" + said,)),
    "a folder of another computer": lambda said: _compiler("includepaths", "", ("D:/" + said,)),
    "a define": lambda said: _compiler("definedsymbols", "", (said,)),
    "a flag": lambda said: _compiler("otherflags", "", (said,)),
    "the optimization": lambda said: _compiler("optimization.level", "o." + said),
    "the standard": lambda said: _compiler("languagestandard", "o." + said),
    "the linker script": lambda said: _linker("script", "${ProjDirPath}/" + said),
    "the system calls": lambda said: _linker("systemcalls", "o." + said),
    "a library": lambda said: _linker("libraries", "", (said,)),
    "a library folder": lambda said: _linker("directories", "", ("../" + said,)),
    "the floating-point unit": lambda said: cproject(configuration("Debug", option("option.fpu", "value." + said))),
    "the floating-point calls": lambda said: cproject(configuration("Debug", option("option.floatabi", "value." + said))),
    "a source folder": lambda said: _entry(said, ""),
    "an excluded folder": lambda said: _entry("Core", said),
    "a configuration": lambda said: cproject(configuration("Debug"), configuration("Release"), configuration(said)),
    "a folder with its own settings": lambda said: cproject(
        configuration("Debug", others=f'<folderInfo resourcePath="{said}"><toolChain/></folderInfo>')
    ),
}


@pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")
@pytest.mark.parametrize("what", [*SAID, "a link", "the name"])
def test_nothing_the_project_says_is_a_command_of_cmake(tmp_path, what):
    """Setting a project up runs what its CMake files say: the .cproject of someone else is read as texts, never as commands."""
    mark = tmp_path / "ran"
    command = f'&#10;file(WRITE {mark.as_posix()} "")&#10;'
    for said in (f"x){command}set(z ", f'x"){command}set(z "', command, f"{command}#"):
        said = said.replace('"', "&quot;")
        link = f"<link><name>{said}</name><type>1</type><locationURI>elsewhere:/{said}</locationURI></link>" if what == "a link" else ""
        settings = SAID[what](said) if what in SAID else cproject(configuration("Debug"))
        written = cmake_files(read(settings, project_file(said if what == "the name" else "firmware", links=link)))
        for name, text in written.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        (tmp_path / "main.c").write_text("")
        (tmp_path / "cmake/gcc-arm-none-eabi.cmake").write_text("")  # the compiler of this computer, or none, will do
        lists = tmp_path / "CMakeLists.txt"
        lists.write_text(lists.read_text().replace(" C ASM)", " NONE)"))
        subprocess.run(["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build")], capture_output=True)
        assert not mark.exists(), said


def test_nothing_is_taken_out_when_nothing_is():
    assert "FILTER" not in lists() and "REGEX REPLACE" not in lists()


def test_the_program_and_the_folders_it_includes():
    text = lists()
    assert "add_executable(firmware ${SOURCES})" in text
    assert "target_include_directories(firmware PRIVATE\n    Core/Inc)" in text


def test_the_project_folder_as_an_include_folder():
    debug = Settings("Debug", c=Compiler(includes=("",)))
    assert "target_include_directories(firmware PRIVATE\n    ${CMAKE_CURRENT_LIST_DIR})" in lists(debug=debug)


def test_the_defines_of_both_configurations():
    debug = Settings("Debug", c=Compiler(defines=("DEBUG", "USE_HAL_DRIVER"), standard="gnu11"))
    release = Settings("Release", c=Compiler(defines=("USE_HAL_DRIVER", "NDEBUG"), level="os"))
    text = lists(debug=debug, release=release)
    assert '    "$<$<CONFIG:Debug>:DEBUG>"' in text
    assert '    "$<$<CONFIG:Release>:NDEBUG>"' in text
    assert "\n    USE_HAL_DRIVER" in text


def test_the_defines_and_the_folders_of_the_assembler_alone():
    asm = Compiler(defines=("ASM_ONLY",), includes=("Asm/Inc",))
    text = lists(debug=Settings("Debug", c=Compiler(includes=("Core/Inc",)), asm=asm))
    assert '    "$<$<COMPILE_LANGUAGE:ASM>:ASM_ONLY>"' in text
    assert '    "$<$<COMPILE_LANGUAGE:ASM>:${CMAKE_CURRENT_LIST_DIR}/Asm/Inc>"' in text


def test_a_define_with_parentheses_arrives_whole():
    debug = Settings("Debug", c=Compiler(defines=("__weak=__attribute__((weak))",)))
    assert '\n    "__weak=__attribute__((weak))"' in lists(debug=debug)


def test_a_define_cmake_cannot_take_is_left_out_and_said():
    debug = Settings("Debug", c=Compiler(defines=("WRONG\nLINE", "$<TARGET_FILE:x>")))
    text = lists(debug=debug)
    assert "#   The define WRONG LINE is left out: CMake cannot take it" in text
    assert "#   The define $<TARGET_FILE:x> is left out: CMake cannot take it" in text
    assert "target_compile_definitions" not in text


def test_how_each_language_is_compiled():
    text = lists()
    assert "target_compile_options(firmware PRIVATE\n    -mcpu=cortex-m4\n    -mthumb\n    -mfpu=fpv4-sp-d16\n    -mfloat-abi=hard\n" in text
    assert "\n    -ffunction-sections\n    -fdata-sections\n    -Wall\n    --specs=nano.specs" in text
    assert '    "$<$<COMPILE_LANGUAGE:C>:-std=gnu11>"' in text
    assert '    "$<$<COMPILE_LANGUAGE:ASM>:SHELL:-x assembler-with-cpp>"' in text


def test_how_a_project_written_in_cpp_is_compiled():
    text = lists(cpp=True, debug=Settings("Debug", cxx=Compiler(standard="gnu++17", flags=("-fno-threadsafe-statics",))))
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-std=gnu++17>"' in text
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-fno-exceptions>"' in text
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-fno-rtti>"' in text
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-fno-use-cxa-atexit>"' in text
    assert '    "$<$<COMPILE_LANGUAGE:CXX>:-fno-threadsafe-statics>"' in text


def test_a_chip_without_a_floating_point_unit_gets_no_mfpu():
    text = lists(fpu="", floatabi="soft")
    assert "-mfpu" not in text
    assert "    -mfloat-abi=soft" in text


def test_what_the_link_needs():
    link = Linker(script="STM32F407VGTX_FLASH.ld", libraries=("m", "stdc++"), directories=("Drivers/CMSIS",), flags=("-Wl,--print-memory-usage",))
    text = lists(debug=Settings("Debug", c=Compiler(includes=("Core/Inc",)), link=link))
    assert "target_link_options(firmware PRIVATE\n    -mcpu=cortex-m4\n    -mthumb\n    -mfpu=fpv4-sp-d16\n    -mfloat-abi=hard\n" in text
    assert '\n    "-T${CMAKE_CURRENT_LIST_DIR}/STM32F407VGTX_FLASH.ld"' in text
    assert "\n    --specs=nano.specs\n    --specs=nosys.specs\n    -Wl,--gc-sections\n    -static\n    -Wl,-Map=firmware.map" in text
    assert '\n    "-L${CMAKE_CURRENT_LIST_DIR}/Drivers/CMSIS"' in text
    assert "\n    -Wl,--print-memory-usage)" in text


def test_the_floating_point_printf_and_scanf():
    assert '\n    "SHELL:-u _printf_float"' in lists(printf_float=True)
    assert '\n    "SHELL:-u _scanf_float"' in lists(scanf_float=True)
    assert "_printf_float" not in lists()


def test_the_libraries_of_the_group():
    link = Linker(libraries=("m",))
    assert "target_link_libraries(firmware PRIVATE\n    -lm\n    -Wl,--start-group\n    -lc\n    -lm\n    -Wl,--end-group)" in lists(
        debug=Settings("Debug", link=link)
    )
    assert "\n    -lstdc++\n    -lsupc++\n    -Wl,--end-group)" in lists(cpp=True, debug=Settings("Debug", link=link))


def test_the_script_the_link_depends_on():
    link = Linker(script="x.ld")
    assert 'set_target_properties(firmware PROPERTIES\n    SUFFIX .elf\n    LINK_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/x.ld")' in lists(
        debug=Settings("Debug", link=link)
    )
    assert "set_target_properties(firmware PROPERTIES\n    SUFFIX .elf)" in lists()


def test_the_images_of_the_program():
    text = lists(hex=True, binary=True)
    assert "add_custom_command(TARGET firmware POST_BUILD COMMAND ${CMAKE_OBJCOPY} -O ihex $<TARGET_FILE:firmware> firmware.hex)" in text
    assert "add_custom_command(TARGET firmware POST_BUILD COMMAND ${CMAKE_OBJCOPY} -O binary $<TARGET_FILE:firmware> firmware.bin)" in text
    assert "OBJCOPY" not in lists()


def test_the_name_cmake_takes():
    text = lists(name="my project (2)")
    assert "project(my_project__2_ C ASM)" in text
    assert "add_executable(my_project__2_ ${SOURCES})" in text


def test_the_toolchain_of_the_board():
    text = cmake_files(project())["cmake/gcc-arm-none-eabi.cmake"]
    for line in (
        "set(CMAKE_SYSTEM_NAME Generic)",
        "set(CMAKE_SYSTEM_PROCESSOR arm)",
        "set(CMAKE_C_COMPILER arm-none-eabi-gcc)",
        "set(CMAKE_CXX_COMPILER arm-none-eabi-g++)",
        "set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)",
        "set(CMAKE_OBJCOPY arm-none-eabi-objcopy)",
        "set(CMAKE_SIZE arm-none-eabi-size)",
        "set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)",
    ):
        assert line in text.splitlines()


def test_the_files_of_one_project_come_from_its_texts():
    compiler = tool("tool.c.compiler", option("tool.c.compiler.option.includepaths", "", ("../Core/Inc",)))
    linker = tool("tool.c.linker", option("tool.c.linker.option.script", "../STM32F407VGTX_FLASH.ld"))
    project_of_its_own = read(
        cproject(configuration("Debug", compiler + linker, entries='<entry kind="sourcePath" name="Core"/>')), project_file("blinky")
    )
    files = cmake_files(project_of_its_own)
    assert "project(blinky C ASM)" in files["CMakeLists.txt"]
    assert "\n    Core/*.c" in files["CMakeLists.txt"]
    assert '\n    "-T${CMAKE_CURRENT_LIST_DIR}/STM32F407VGTX_FLASH.ld"' in files["CMakeLists.txt"]
    assert "\n    Core/Inc)" in files["CMakeLists.txt"]


@pytest.mark.skipif(not all(shutil.which(one) for one in ("cmake", "ninja", "arm-none-eabi-gcc")), reason="no cmake, ninja and arm-none-eabi-gcc")
@pytest.mark.parametrize("folder", ["plain", "my (new) c++ work #1, a"])
def test_the_files_build_a_tiny_program(tmp_path, folder):
    """A startup in assembler, a main.c, a linker script, a broken file the entries leave out, and a define with
    parentheses: the .elf is there, so the text Candide writes builds."""
    tmp_path = tmp_path / folder
    (tmp_path / "Core/Src").mkdir(parents=True)
    (tmp_path / "Core/Startup").mkdir()
    (tmp_path / "Core/Inc").mkdir()
    (tmp_path / "Core/Left").mkdir()
    (tmp_path / "Core/Inc/board.h").write_text("#define LED_PIN 1U\n")
    (tmp_path / "Core/Src/main.c").write_text(
        '#include <stdint.h>\n#include "board.h"\n\nvolatile uint32_t ticks;\n\nint main(void)\n{\n  while (1) {\n    ticks += LED_PIN;\n  }\n}\n'
    )
    (tmp_path / "Core/Startup/startup_stm32f407vgtx.s").write_text(
        "  .syntax unified\n  .thumb\n\n  .text\n  .global Reset_Handler\n  .thumb_func\nReset_Handler:\n  bl main\nloop:\n  b loop\n"
    )
    (tmp_path / "Core/Left/broken.c").write_text("this is no C at all\n")
    (tmp_path / "STM32F407VGTX_FLASH.ld").write_text(
        "ENTRY(Reset_Handler)\n\nMEMORY\n{\n  FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 512K\n  RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 128K\n}\n\nSECTIONS\n{\n"
        "  .text : { KEEP(*(.isr_vector)) *(.text*) *(.rodata*) *(.ARM.exidx*) . = ALIGN(4); } > FLASH\n"
        "  .data : { *(.data*) } > RAM\n  .bss : { *(.bss*) *(COMMON) } > RAM\n"
        "  __bss_start = .; _end = .; end = .; _estack = ORIGIN(RAM) + LENGTH(RAM); _stack = _estack;\n}\n"
    )
    compiler = tool(
        "tool.c.compiler",
        option("tool.c.compiler.option.includepaths", "", ("../Core/Inc",)),
        option("tool.c.compiler.option.definedsymbols", "", ("__weak=__attribute__((weak))",)),
    )
    linker = tool("tool.c.linker", option("tool.c.linker.option.script", "../STM32F407VGTX_FLASH.ld"))
    entries = '<entry kind="sourcePath" name="Core" excluding="Left"/>'
    files = cmake_files(read(cproject(configuration("Debug", compiler + linker, entries=entries)), project_file("tiny")))
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    configured = subprocess.run(["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build"), "-G", "Ninja"], capture_output=True, text=True)
    assert configured.returncode == 0, configured.stderr
    built = subprocess.run(["cmake", "--build", str(tmp_path / "build")], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    assert (tmp_path / "build" / "tiny.elf").is_file()


def test_a_library_is_a_name_and_no_command_of_the_shell():
    link = Linker(libraries=("m", ":libPDMFilter_CM4_GCC_wc32.a", "x$(touch ran)", "y; touch ran", "-T other.ld", "arm_cortexM4lf_math"))
    text = lists(debug=Settings("Debug", link=link))
    assert "PRIVATE\n    -lm\n    -l:libPDMFilter_CM4_GCC_wc32.a\n    -larm_cortexM4lf_math\n    -Wl,--start-group" in text
    assert text.count("is left out: it is no name of a library") == 3
