"""Writing the two CMake files of a project of STM32CubeIDE: the CMakeLists.txt that builds it, and the toolchain of
the board's compiler. Pure."""

from __future__ import annotations

import re

from candide.plugins.cube_ide import CubeProject, Sources

_TOOLCHAIN = "cmake/gcc-arm-none-eabi.cmake"
_HEAD = "# Written by Candide from the files of STM32CubeIDE (.cproject and .project)."
_YOURS = "# It is yours to change: Candide does not write it again."
_HERE = "${CMAKE_CURRENT_LIST_DIR}"
_AS_STS = """if(CMAKE_C_COMPILER_VERSION VERSION_GREATER_EQUAL 14) # the GCC of STM32CubeIDE only warns of what these refuse
  add_compile_options("$<$<COMPILE_LANGUAGE:C>:-fpermissive>")
endif()""".splitlines()
_CXX_ONLY = ("-fno-exceptions", "-fno-rtti", "-fno-use-cxa-atexit")
_CANNOT = re.compile(r"[\x00-\x1f\x7f]|\$<")
_IN_REGEX = re.compile(r"[][+.*()^$?|\\{}]")
_LIBRARY = re.compile(r":?[A-Za-z0-9_][\w.+-]*", re.ASCII)
_PLAIN = re.compile(r"[\w./+=*,-]+")  # needs no quotes


def cmake_files(
    project: CubeProject, head: str = _HEAD, extra_options: tuple[str, ...] = (), last_includes: tuple[str, ...] = ()
) -> dict[str, str]:
    """The files that build the project with CMake: its CMakeLists.txt, and the toolchain the file names. `head`: the line that says
    what wrote it; `extra_options`: the words of the compiler the project needs after its own; `last_includes`: the folders C and C++
    include after those of the project."""
    left_out = list(project.unread)
    body = _body(project, left_out, extra_options, last_includes)
    said = ["#", "# To check:", *(f"#   {' '.join(one.split())}" for one in left_out)] if left_out else []
    return {"CMakeLists.txt": "\n".join([head, _YOURS, *said, "", *body]), _TOOLCHAIN: _toolchain()}


def _body(project: CubeProject, left_out: list[str], extra_options: tuple[str, ...], last_includes: tuple[str, ...]) -> list[str]:
    """The lines of the CMakeLists.txt, its blocks one after the other, an empty line between them."""
    name = _name(project.name)
    blocks = [
        _beginning(project, name),
        _flags(project),
        _sources(project, left_out),
        [f"add_executable({name} ${{SOURCES}})"],
        _includes(project, name, left_out, last_includes),
        _defines(project, name, left_out),
        _compile_options(project, name, left_out, extra_options),
        _link_options(project, name, left_out),
        _libraries(project, name, left_out),
        _properties(project, name),
        _images(project, name),
    ]
    return [line for block in blocks if block for line in (*block, "")]


def _beginning(project: CubeProject, name: str) -> list[str]:
    """What CMake must know first: the version it needs, the toolchain of the board, the build type and the project."""
    return [
        "cmake_minimum_required(VERSION 3.22)",
        "if(NOT CMAKE_TOOLCHAIN_FILE)",
        f"  set(CMAKE_TOOLCHAIN_FILE {_HERE}/{_TOOLCHAIN})",
        "endif()",
        "if(NOT CMAKE_BUILD_TYPE)",
        "  set(CMAKE_BUILD_TYPE Debug)",
        "endif()",
        f"project({name} {'C CXX' if project.cpp else 'C'} ASM)",
    ]


def _flags(project: CubeProject) -> list[str]:
    """What each configuration asks of the compilers: its optimization, and debug information for the one that debugs."""
    lines = [f'set(CMAKE_C_FLAGS_DEBUG "{_optimization(project.debug.c.level, "o0")} -g3")']
    if project.cpp:
        lines.append(f'set(CMAKE_CXX_FLAGS_DEBUG "{_optimization(project.debug.cxx.level, "o0")} -g3")')
    if project.release is not None:
        lines.append(f'set(CMAKE_C_FLAGS_RELEASE "{_optimization(project.release.c.level, "os")}")')
    if project.cpp and project.release is not None:
        lines.append(f'set(CMAKE_CXX_FLAGS_RELEASE "{_optimization(project.release.cxx.level, "os")}")')
    return [*lines, *_AS_STS]


def _optimization(level: str, usual: str) -> str:
    """The flag of an optimization level, -O0 for o0 and -Ofast for ofast; that of `usual` when the project says none."""
    return f"-O{(level or usual)[1:]}"


def _sources(project: CubeProject, left_out: list[str]) -> list[str]:
    """The glob of each source folder, the files linked from elsewhere, and what is taken out of them: all from the project's own folder,
    whose path may hold anything."""
    kept = [one for one in project.sources.folders if not _refused_path(one, left_out, "source folder")]
    globs = [_quote(_glob(folder, ending)) for folder in kept for ending in _endings(project.cpp)]
    globs += [_quote(_as_is(one)) for one in project.sources.files if not _refused_path(one, left_out, "file")]
    return [*_call(f"file(GLOB_RECURSE SOURCES RELATIVE {_HERE} CONFIGURE_DEPENDS", globs or [_quote("*.c")]), *_filters(project.sources, left_out)]


def _glob(folder: str, ending: str) -> str:
    """The glob of the sources of one ending in one folder, the project's own folder when it has no name."""
    return f"{_as_is(folder)}/*{ending}" if folder else f"*{ending}"


def _as_is(path: str) -> str:
    """For a glob: a folder may be named "a[1]"."""
    return re.sub(r"[\[*?]", r"[\g<0>]", path)


def _endings(cpp: bool) -> tuple[str, ...]:
    """The endings of the sources of the project: one written in C builds no C++."""
    return (".c", ".cc", ".cpp", ".cxx", ".s", ".S") if cpp else (".c", ".s", ".S")


def _filters(sources: Sources, left_out: list[str]) -> list[str]:
    """The lines that take the excluded files and folders out of the sources."""
    taken_out = [*((one, "$") for one in sources.excluded_files), *((one, "/") for one in sources.excluded_folders)]
    kept = [(one, end) for one, end in taken_out if not _refused_path(one, left_out, "excluded path")]
    return [f'list(FILTER SOURCES EXCLUDE REGEX "{_escaped(f"^{_pattern(one)}{end}")}")' for one, end in kept]


def _pattern(glob: str) -> str:
    """CMake's regular expression for a glob of the project: * stays in one folder, ** goes through them."""
    wild = {"**": ".*", "*": "[^/]*", "?": "[^/]"}
    return "".join(wild.get(one) or _IN_REGEX.sub(r"\\\g<0>", one) for one in re.split(r"(\*{1,2}|\?)", glob) if one)


def _includes(project: CubeProject, name: str, left_out: list[str], last_includes: tuple[str, ...] = ()) -> list[str]:
    """The folders C and C++ include, those only the assembler does, and those the project needs last."""
    common = tuple(dict.fromkeys((*project.debug.c.includes, *project.debug.cxx.includes)))
    own = [one for one in dict.fromkeys(project.debug.asm.includes) if one not in common]
    words = _kept([_folder(one, left_out) for one in common]) + _kept([_asm_folder(one, left_out) for one in own])
    words += _kept([_folder(one, left_out) for one in last_includes])
    return [] if not words else _call(f"target_include_directories({name} PRIVATE", words)


def _defines(project: CubeProject, name: str, left_out: list[str]) -> list[str]:
    """The symbols of both configurations, those each keeps for itself, and those only the assembler gets."""
    debug = tuple(dict.fromkeys((*project.debug.c.defines, *project.debug.cxx.defines)))
    release = () if project.release is None else tuple(dict.fromkeys((*project.release.c.defines, *project.release.cxx.defines)))
    words = [_debug_define(one, release, left_out, project.release is not None) for one in debug]
    words += [_in("CONFIG:Release", one, left_out, "define") for one in release if one not in debug]
    words += [_in("COMPILE_LANGUAGE:ASM", one, left_out, "define") for one in project.debug.asm.defines if one not in debug]
    kept = _kept(words)
    return [] if not kept else _call(f"target_compile_definitions({name} PRIVATE", kept)


def _debug_define(one: str, release: tuple[str, ...], left_out: list[str], kept_apart: bool) -> str | None:
    """A symbol of the debug configuration, for that configuration alone when only it has it."""
    return _in("CONFIG:Debug", one, left_out, "define") if kept_apart and one not in release else _text(one, left_out, "define")


def _compile_options(project: CubeProject, name: str, left_out: list[str], extra_options: tuple[str, ...] = ()) -> list[str]:
    """How each language is compiled: the processor of the chip, then what the compiler of each language adds, and what the project
    needs besides."""
    words = _cpu_flags(project) + ["-ffunction-sections", "-fdata-sections", "-Wall"]
    if project.nano:
        words.append("--specs=nano.specs")
    words += _by_language("C", (f"-std={project.debug.c.standard or 'gnu11'}", *project.debug.c.flags), left_out)
    if project.cpp:
        words += _by_language("CXX", (f"-std={project.debug.cxx.standard or 'gnu++14'}", *_CXX_ONLY, *project.debug.cxx.flags), left_out)
    words.append('"$<$<COMPILE_LANGUAGE:ASM>:SHELL:-x assembler-with-cpp>"')
    words += _by_language("ASM", project.debug.asm.flags, left_out)
    words += list(extra_options)
    return _call(f"target_compile_options({name} PRIVATE", words)


def _by_language(language: str, words: tuple[str, ...], left_out: list[str]) -> list[str]:
    """The flags one language only gets, as the IDE keeps them apart."""
    return _kept([_in(f"COMPILE_LANGUAGE:{language}", one, left_out, "flag") for one in words])


def _cpu_flags(project: CubeProject) -> list[str]:
    """The flags of the processor of the chip, and of its floating point unit when it has one."""
    return [f"-mcpu={project.cpu}", "-mthumb", *([f"-mfpu={project.fpu}"] if project.fpu else []), f"-mfloat-abi={project.floatabi}"]


def _link_options(project: CubeProject, name: str, left_out: list[str]) -> list[str]:
    """What the link needs: the processor, the script, the two C libraries, the map of the program and its flags."""
    link = project.debug.link
    words = _cpu_flags(project)
    if script := _script(project, left_out):
        words.append(f'"-T{script}"')
    if project.nano:
        words.append("--specs=nano.specs")
    if link.systemcalls:
        words.append(f"--specs={link.systemcalls}.specs")
    if link.gc_sections:
        words.append("-Wl,--gc-sections")
    words += ["-static", f"-Wl,-Map={name}.map"]
    words += _kept([_library_folder(one, left_out) for one in link.directories])
    words += [f'"SHELL:-u _{one}_float"' for wanted, one in ((project.printf_float, "printf"), (project.scanf_float, "scanf")) if wanted]
    words += _kept([_text(one, left_out, "flag") for one in link.flags])
    return _call(f"target_link_options({name} PRIVATE", _kept(words))


def _is_a_library(one: str, left_out: list[str]) -> bool:
    """A name and nothing else: CMake gives a -l to the shell as it is."""
    if _LIBRARY.fullmatch(one):
        return True
    left_out.append(f"The library {one} is left out: it is no name of a library")
    return False


def _script(project: CubeProject, left_out: list[str]) -> str:
    """Where the linker script is, escaped; "" without one."""
    script = project.debug.link.script
    return f"{_HERE}/{_escaped(script)}" if script and not _refused_path(script, left_out, "linker script") else ""


def _library_folder(one: str, left_out: list[str]) -> str | None:
    """Where the linker looks for a library: from the project's own folder, as CMake runs the compiler from the build."""
    return None if _refused_path(one, left_out, "library folder") else f'"-L{_HERE}{"/" if one else ""}{_escaped(one)}"'


def _libraries(project: CubeProject, name: str, left_out: list[str]) -> list[str]:
    """What is linked: the libraries of the project, then the C library's and C++'s, in one group."""
    own = [f"-l{one}" for one in project.debug.link.libraries if _is_a_library(one, left_out)]
    group = ["-Wl,--start-group", "-lc", "-lm", *(["-lstdc++", "-lsupc++"] if project.cpp else ()), "-Wl,--end-group"]
    return _call(f"target_link_libraries({name} PRIVATE", [*own, *group])


def _properties(project: CubeProject, name: str) -> list[str]:
    """What the program is: a .elf, linked with the script of the project."""
    words = ["SUFFIX .elf"]
    if script := _script(project, []):
        words.append(f'LINK_DEPENDS "{script}"')
    return _call(f"set_target_properties({name} PROPERTIES", words)


def _images(project: CubeProject, name: str) -> list[str]:
    """The images the project asked for beside the .elf: its .hex and its .bin."""
    asked = (("ihex", "hex", project.hex), ("binary", "bin", project.binary))
    return [
        f"add_custom_command(TARGET {name} POST_BUILD COMMAND ${{CMAKE_OBJCOPY}} -O {output} $<TARGET_FILE:{name}> {name}.{ending})"
        for output, ending, wanted in asked
        if wanted
    ]


def _toolchain() -> str:
    """The file that makes CMake use the compiler of the board, arm-none-eabi."""
    return "\n".join(
        [
            "set(CMAKE_SYSTEM_NAME Generic)",
            "set(CMAKE_SYSTEM_PROCESSOR arm)",
            "",
            "set(CMAKE_C_COMPILER arm-none-eabi-gcc)",
            "set(CMAKE_CXX_COMPILER arm-none-eabi-g++)",
            "set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)",
            "set(CMAKE_OBJCOPY arm-none-eabi-objcopy)",
            "set(CMAKE_SIZE arm-none-eabi-size)",
            "",
            "set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)",
            "",
        ]
    )


def _name(name: str) -> str:
    """The name CMake takes for the project: letters, digits and _ . + -, any other becomes one _."""
    return "".join(one if one.isalnum() or one in "_.+-" else "_" for one in name) or "project"


def _call(command: str, words: list[str]) -> list[str]:
    """A command of CMake with one argument a line, its closing parenthesis on the last one."""
    return [command, *(f"    {one}" for one in words[:-1]), f"    {words[-1]})"]


def _kept(words) -> list[str]:
    """The words CMake can take, the ones left out gone."""
    return [one for one in words if one is not None]


def _text(one: str, left_out: list[str], kind: str) -> str | None:
    """A text of the project as one argument of CMake; None, and said, when CMake cannot take it."""
    return None if _refused(one, left_out, kind) else _quote(one)


def _in(condition: str, one: str, left_out: list[str], kind: str) -> str | None:
    """A text of the project for one language or one configuration only; None, and said, when CMake cannot take it."""
    return None if _refused(one, left_out, kind) else f'"$<$<{condition}>:{_plain(one)}>"'


def _folder(one: str, left_out: list[str]) -> str | None:
    """A folder of the project as CMake takes it, the project's own folder for an empty path."""
    if not one:
        return _HERE
    return None if _refused_path(one, left_out, "include folder") else _quote(one)


def _asm_folder(one: str, left_out: list[str]) -> str | None:
    """A folder only the assembler includes: in full, since CMake does not look at what a condition holds."""
    return None if _refused_path(one, left_out, "include folder") else f'"$<$<COMPILE_LANGUAGE:ASM>:{_HERE}{"/" if one else ""}{_plain(one)}>"'


def _refused_path(one: str, left_out: list[str], kind: str) -> bool:
    """As `_refused`; and CMake has lists of paths, separated by the ";" that one may hold."""
    if ";" not in one:
        return _refused(one, left_out, kind)
    left_out.append(f"The {kind} {one} is left out: CMake cannot take its ;")
    return True


def _refused(one: str, left_out: list[str], kind: str) -> bool:
    """Whether CMake cannot take the text at all, in which case it is said."""
    if _CANNOT.search(one) is None:
        return False
    left_out.append(f"The {kind} {one} is left out: CMake cannot take it")
    return True


def _quote(one: str) -> str:
    """A text of the project as one argument of CMake: no character of it is CMake's own."""
    return one if _PLAIN.fullmatch(one) else f'"{_escaped(one)}"'


def _escaped(one: str) -> str:
    """What CMake holds of a text of the project between quotes: its backslash, its quote, its $ and its ; escaped."""
    return one.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace(";", "\\;")


def _plain(one: str) -> str:
    """The same inside a generator expression, which a > would end."""
    return _escaped(one).replace(">", "$<ANGLE-R>")
