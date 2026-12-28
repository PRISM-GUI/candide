"""Writing the files that build a project of Keil µVision with CMake: its CMakeLists.txt, the toolchain of the board's compiler, the
startup file and the linker script in the words of GCC, and what GCC needs beside them. Pure."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Collection

from candide.plugins import cube_cmake
from candide.plugins.cube_ide import Compiler, CubeProject, Linker, Settings, Sources
from candide.plugins.keil import KeilProject
from candide.plugins.keil_startup import Startup, is_for_armasm, linker_script, read_startup, startup_file
from candide.plugins.keil_support import OLD_CORE, PRINTF, WORDS

_NAMES = "cmake/names"
_MOST_NAMES = 200
_MOST_HEADERS, _MOST_HEADER_BYTES = 2_000, 1 << 20
_MOST_FUNCTIONS = 10
_C_ENDINGS = (".c", ".cc", ".cpp", ".cxx")
_OLD_CORE = "core_cm3.c"
_WORDS = '"$<$<COMPILE_LANGUAGE:C,CXX>:SHELL:-include \\"${CMAKE_CURRENT_LIST_DIR}/cmake/keil.h\\">"'
_PLAIN_NAME = re.compile(r"[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*")
_NO_PATH = re.compile(r'["\\\x00-\x1f]')  # in what is written between the quotes of an #include
_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^>"]+)[>"]', re.MULTILINE)
_FPUTC = re.compile(r"^[ \t]*int[ \t]+fputc[ \t]*\(", re.MULTILINE)
_WRITE = re.compile(r"^[ \t]*int[ \t]+_write[ \t]*\(", re.MULTILINE)
_STREXB = re.compile(r'strexb\s+%0\s*,\s*%2\s*,\s*\[%1\]"\s*:\s*"=r"')
_ARM_ASM = re.compile(r"^[ \t]*(?:static[ \t]+)?__asm[ \t]+[A-Za-z_]\w*[ \t]+\w+[ \t]*\(", re.MULTILINE)
_SMALL_FUNCTION = re.compile(r"[ \t]*__asm[ \t]+(?P<head>\w+[ \t]+\w+[ \t]*\([\w \t,*]*\))\s*\{(?P<body>[^{}]*)\}", re.ASCII)
_REMARK = re.compile(r"//[^\n]*|;[^\n]*|/\*.*?\*/", re.DOTALL)
_INSTRUCTION = re.compile(r"(?!IT)(?!.*\b\d+[bf]\b)[A-Za-z]{1,8}(?: [\w ,\[\]]+)?", re.ASCII)  # without a constant, a label or a name of the program
_MOST_INSTRUCTIONS, _MOST_LETTERS = 6, 1_000
_MOST_LETTERS_READ = 200_000_000  # ST's sources with all their headers are 30 million
_PORTABLE = re.compile(r"^(?P<before>.+)/portable/RVDS/(?P<core>[^/]+)/port\.c$")


def keil_files(
    project: KeilProject,
    texts: Callable[[str], str | None],
    there: Callable[[str], bool],
    listing: Callable[[str], Collection[str]],
    top: str,
    file: str = "",
) -> dict[str, str]:
    """The files that build the project with CMake, by their names from the folder `top`, where the CMakeLists.txt goes; the paths of
    the project are made relative to it. `file`: the name of the file they are written from. `texts`: the text of a file of the project, or None when it has none to read; `there`: whether
    the project has this path; `listing`: the names a folder of the project has, as the disk writes them, "" being the project's own
    folder — a header of another case is found by those names and not by asking the disk, which tells nothing of the case on a Mac or on
    Windows. Pure."""
    notes: list[str] = []
    read = _Texts(texts)
    startup, sources = _without_the_assembly_of_arm(project.sources, read, top, notes)
    sources, includes = _for_gcc(sources, project.includes, there, notes)
    before, sources = sources, _without_the_old_core_cm3(sources, read, notes)
    _of_the_assembly_of_arm(sources, read, top, notes)
    _of_cmsis(includes, listing, notes)
    files = [_under(top, one) for one in sources]
    written: dict[str, str] = {}
    if len(sources) < len(before):
        files.append(f"cmake/{_OLD_CORE}")
        written[f"cmake/{_OLD_CORE}"] = OLD_CORE
    if startup is None:
        notes.append("No startup file was found: the program has no table of interrupts")
    else:
        files.append("cmake/startup.s")
        written["cmake/startup.s"] = startup_file(startup)
    if _needs_printf(sources, read):
        files.append("cmake/printf.c")
        written["cmake/printf.c"] = PRINTF
    written["cmake/keil.h"] = WORDS
    script = f"cmake/{cube_cmake._name(project.device or project.name)}_FLASH.ld"  # as STM32CubeIDE names it: Candide knows the chip by it
    written[script] = linker_script(project.rom, project.ram, startup or Startup(()))
    names = _names_of_another_case(includes, sources, read, listing, top)
    written |= names
    project_for_cmake = _cube_project(project, files, [_under(top, one) for one in includes], script, notes)
    head = f"# Written by Candide from the project of Keil uVision ({' '.join((file or f"{project.name}.uvprojx").split())})."
    written_from_cube = cube_cmake.cmake_files(project_for_cmake, head=head, extra_options=(_WORDS,), last_includes=(_NAMES,) if names else ())
    return {**written_from_cube, **written}


def _cube_project(project: KeilProject, files: list[str], includes: list[str], script: str, notes: list[str]) -> CubeProject:
    """What the writer of the files of STM32CubeIDE is given: the same project, as the files of that one say it."""
    debug = Settings(
        "Debug",
        c=Compiler(defines=project.defines, includes=tuple(includes), standard="gnu11", level="og"),
        cxx=Compiler(standard="gnu++14", level="og"),
        link=Linker(script=script),
    )
    return CubeProject(
        name=project.name,
        chip=project.device,
        cpu=project.cpu,
        cpp=project.cpp,
        debug=debug,
        release=Settings("Release", c=Compiler(defines=project.defines, level="os"), cxx=Compiler(level="os")),
        fpu=project.fpu,
        floatabi=project.floatabi,
        nano=True,
        sources=Sources(files=tuple(files)),
        unread=(*project.notes, *notes),
    )


class _Texts:
    """The texts of the files of the project, read once each, up to what all of them may hold together."""

    def __init__(self, texts: Callable[[str], str | None]):
        self._texts = texts
        self._read: dict[str, str | None] = {}
        self._left = _MOST_LETTERS_READ

    def __call__(self, path: str) -> str | None:
        if path not in self._read:
            self._read[path] = self._texts(path) if self._left > 0 else None
            self._left -= len(self._read[path] or "")
        return self._read[path]


def _under(top: str, path: str) -> str:
    """A path of the project, from the folder the CMakeLists.txt goes in."""
    return path if top in ("", ".") else posixpath.relpath(path, top)


def _without_the_assembly_of_arm(sources: tuple[str, ...], read: _Texts, top: str, notes: list[str]) -> tuple[Startup | None, list[str]]:
    """The sources GCC reads, the startup file of the project taken apart for it, and a note for each other file of ARM's assembly."""
    kept: list[str] = []
    startup: Startup | None = None
    for path in sources:
        text = read(path)
        if text is None or not is_for_armasm(text):
            kept.append(path)
            continue
        found = None if startup is not None else read_startup(text)
        if found is not None:
            startup = found
            if found.more:
                notes.append(f"{_under(top, path)} does more before main than cmake/startup.s: {'; '.join(found.more[:_MOST_INSTRUCTIONS])}")
            continue
        notes.append(f"{_under(top, path)} is in the language of ARM's assembler, which GCC does not read: it is left out")
    return startup, kept


def _for_gcc(
    sources: list[str], includes: tuple[str, ...], there: Callable[[str], bool], notes: list[str]
) -> tuple[list[str], list[str]]:
    """The sources, FreeRTOS's port for ARM's compiler changed for the one of GCC, and the folders, the folder of that port too."""
    kept: list[str] = []
    swapped: dict[str, str] = {}
    for path in sources:
        found = _PORTABLE.match(path)
        if found is None:
            kept.append(path)
            continue
        port = f"{found['before']}/portable/GCC/{found['core']}/port.c"
        if not there(port):
            notes.append(f"FreeRTOS's port is the one for ARM's compiler, which GCC does not compile: the one for GCC goes to {port}")
            kept.append(path)
            continue
        swapped[f"{found['before']}/portable/RVDS/{found['core']}"] = f"{found['before']}/portable/GCC/{found['core']}"
        kept.append(port)
    return list(dict.fromkeys(kept)), [swapped.get(one, one) for one in includes]


def _without_the_old_core_cm3(sources: list[str], read: _Texts, notes: list[str]) -> list[str]:
    """The sources, the old core_cm3.c of CMSIS gone: GNU's assembler refuses the STREXB of that version."""
    kept = [one for one in sources if not (posixpath.basename(one).lower() == _OLD_CORE and _STREXB.search(read(one) or "") is not None)]
    if len(kept) != len(sources):
        notes.append(f"{_OLD_CORE} is replaced by cmake/{_OLD_CORE}: GCC refuses that version of it")
    return kept


def _of_the_assembly_of_arm(sources: list[str], read: _Texts, top: str, notes: list[str]) -> None:
    """A note with the place of each function of a C file that is written in ARM's assembly, which GCC writes otherwise."""
    said = 0
    for path in sources:
        if not path.endswith(".c"):
            continue
        text = read(path) or ""
        for found in _ARM_ASM.finditer(text):
            if said >= _MOST_FUNCTIONS:
                return
            line = text.count("\n", 0, found.start()) + 1
            instead = _in_the_words_of_gcc(text[found.start() : found.start() + _MOST_LETTERS])
            how = f"for GCC, write {instead}" if instead else "which GCC writes otherwise: it will not compile"
            notes.append(f"{_under(top, path)}:{line} is a function in ARM's assembly, {how}")
            said += 1


def _in_the_words_of_gcc(text: str) -> str:
    """The same function for GCC, when it is only a few instructions; else ""."""
    found = _SMALL_FUNCTION.match(text)
    if found is None:
        return ""
    lines = [" ".join(line.split()) for line in _REMARK.sub("", found["body"]).splitlines()]
    said = [line for line in lines if line and line.upper() != "PRESERVE8"]
    if not said or len(said) > _MOST_INSTRUCTIONS or not all(_INSTRUCTION.fullmatch(line) for line in said):
        return ""
    return f'__attribute__((naked)) {" ".join(found["head"].split())} {{ __asm volatile("{"; ".join(said)}"); }}'


def _of_cmsis(includes: list[str], listing: Callable[[str], Collection[str]], notes: list[str]) -> None:
    """µVision's copy of CMSIS often comes without the header that GCC reads."""
    names = {name.casefold() for folder in includes for name in listing(folder)}
    if "cmsis_armcc.h" in names and "cmsis_gcc.h" not in names:
        notes.append("cmsis_gcc.h is not in the project, and what needs it does not compile: it is in CMSIS/Core/Include of https://github.com/ARM-software/CMSIS_5")


def _needs_printf(sources: list[str], read: _Texts) -> bool:
    """Whether printf must reach the fputc of the project, which GCC's C library does through _write."""
    texts = [read(path) or "" for path in sources if path.endswith(_C_ENDINGS)]
    return any(_FPUTC.search(one) for one in texts) and not any(_WRITE.search(one) for one in texts)


def _names_of_another_case(
    includes: list[str], sources: list[str], read: _Texts, listing: Callable[[str], Collection[str]], top: str
) -> dict[str, str]:
    """A small file for each header that the project writes in another case than the disk has: `cmake/names/NAME` includes the real one."""
    said = _included_names([(posixpath.dirname(path), read(path) or "") for path in sources], includes, read, listing)
    found: dict[str, str] = {}
    for name, folder in said.items():
        if not _PLAIN_NAME.fullmatch(name) or ".." in name.split("/"):
            continue
        folders = [*includes, folder]
        if any(_located(name, one, listing, False) is not None for one in folders):
            continue
        real = next((path for one in folders if (path := _located(name, one, listing, True)) is not None), None)
        if real is None or _NO_PATH.search(real) or len(found) >= _MOST_NAMES:
            continue
        found[f"{_NAMES}/{name}"] = f'#include "{posixpath.relpath(real, _wrapper(top, name))}"\n'
    return found


def _included_names(
    said: list[tuple[str, str]], includes: list[str], read: _Texts, listing: Callable[[str], Collection[str]]
) -> dict[str, str]:
    """Each name that is included, by the folder of the file that includes it: those of the sources first, then those of the headers of
    the folders the project includes, of which only the files directly in them are read, 2,000 at most and 1 MB each."""
    found: dict[str, str] = {}
    for folder, text in said:
        for one in _INCLUDE.finditer(text):
            found.setdefault(one[1].strip(), folder)
    for folder in includes:
        for header in list(listing(folder))[:_MOST_HEADERS]:
            for one in _INCLUDE.finditer((read(posixpath.join(folder, header) if folder else header) or "")[:_MOST_HEADER_BYTES]):
                found.setdefault(one[1].strip(), folder)
    return found


def _wrapper(top: str, name: str) -> str:
    """The folder of the small file that stands for a header, from the root of the project."""
    return posixpath.join(*(one for one in ("" if top in ("", ".") else top, _NAMES) if one), posixpath.dirname(name))


def _located(name: str, folder: str, listing: Callable[[str], Collection[str]], fold: bool) -> str | None:
    """The real path of a header from a folder of the project, by the names its folders have, in the exact case or in any."""
    real = folder
    for part in name.split("/"):
        wanted = next((one for one in listing(real) if (one.casefold() == part.casefold() if fold else one == part)), None)
        if wanted is None:
            return None
        real = f"{real}/{wanted}" if real else wanted
    return real
