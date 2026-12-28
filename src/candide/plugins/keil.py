"""Reading the file of a project of Keil µVision — its .uvprojx, or the older .uvproj, which is XML of the same shape — into what a CMake
build needs. Pure: the text comes in, a KeilProject goes out."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import NamedTuple

from candide.plugins import cube_ide
from candide.plugins.keil_startup import Memory

Element = ElementTree.Element
_C_SOURCE, _CPP_SOURCE, _ASM_SOURCE, _LIBRARY = "1", "8", "2", "4"
_SOURCES = (_C_SOURCE, _CPP_SOURCE, _ASM_SOURCE)
_MOST = 20  # of the files, or of the folders, of the project that are not there that are named
_MOST_PACKAGES = 8
_DEFINES = re.compile(r"[,\s]+")
_CPUTYPE = re.compile(r'CPUTYPE\("([^"]*)"\)')
_MEMORY = re.compile(r"(IROM|IRAM)\(\s*(0x[0-9A-Fa-f]+|\d+)\s*(?:([,-])\s*(0x[0-9A-Fa-f]+|\d+))?\s*\)")
_OF_A_PACKAGE = re.compile(r"[\\/]PACK[\\/]", re.IGNORECASE)  # where µVision keeps its own, which a note names together
_FAMILY = re.compile(r"STM32F(100|101|102|103|105|107)[A-Z]([0-9A-Z])")
_SIZES = {"4": "LD", "6": "LD", "8": "MD", "B": "MD", "C": "HD", "D": "HD", "E": "HD", "F": "XL", "G": "XL"}
# The words of ARM's compiler that say nothing useful of the program.
_SAYING_NOTHING = ("--c99", "--C99", "--gnu", "--cpp11", "-Ospace", "-Otime", "--split_sections")
_CORES = {
    "cortex-m0": "cortex-m0",
    "cortex-m0+": "cortex-m0plus",
    "cortex-m3": "cortex-m3",
    "cortex-m4": "cortex-m4",
    "cortex-m7": "cortex-m7",
    "cortex-m23": "cortex-m23",
    "cortex-m33": "cortex-m33",
}
_WITH_FPU = ("cortex-m4", "cortex-m7", "cortex-m33")


class KeilError(ValueError):
    """Not a project of Keil µVision, or a file of one that Candide does not read; the message says why."""


@dataclass(frozen=True)
class KeilProject:
    """A project of Keil µVision, as its .uvprojx says it: the chip it is for, the memories of that chip, its sources, and what was
    left out of them."""

    name: str
    device: str
    cpu: str
    fpu: str
    floatabi: str
    rom: Memory
    ram: Memory
    defines: tuple[str, ...]
    includes: tuple[str, ...]
    sources: tuple[str, ...]
    cpp: bool
    notes: tuple[str, ...]


class _Files(NamedTuple):
    """The sources GCC builds, the libraries that ARM's linker needs, and whether one of the sources is C++."""

    sources: list[str]
    libraries: list[str]
    cpp: bool


def read_keil_project(text: str, find: Callable[[str], str | None]) -> KeilProject:
    """What the file of a project of Keil µVision says, for a CMake build. `find`: where a path of the project is — it takes the path
    with `/`, from the folder of the project file, and answers the real path relative to the root of the opened project, or None when
    the project does not have it. Raises KeilError for a file that is no such project's, and for a chip that is no ARM Cortex-M."""
    root = _xml(text)
    target, others = _target_of(root)
    places = _Places(find)
    cpu_text, device = _text_of(target, ".//TargetCommonOption/Cpu"), _text_of(target, ".//TargetCommonOption/Device")
    cpu = _cpu(cpu_text, device)
    fpu, floatabi = _floating_point(cpu, cpu_text, _text_of(target, ".//RvdsVP"))
    notes: list[str] = []
    if others:
        notes.append(f"The other targets are left out: {', '.join(others)}")
    rom, ram = _memories(target, cpu_text, notes)
    notes += _options_of_arms_compiler(target)
    declared = _files(target, places)
    includes = _includes(target, places)
    rte = [found for one in _rte_files(root) if (found := places.file(one, noted=False)) is not None]
    notes += [*declared.libraries, *_packages(root), *places.notes()]
    return KeilProject(
        name=_text_of(target, ".//TargetCommonOption/OutputName") or _text_of(target, "TargetName"),
        device=device,
        cpu=cpu,
        fpu=fpu,
        floatabi=floatabi,
        rom=rom,
        ram=ram,
        defines=_family(device, _defines(target)),
        includes=includes,
        sources=tuple(dict.fromkeys([*declared.sources, *rte])),
        cpp=declared.cpp,
        notes=tuple(notes),
    )


def _xml(text: str) -> Element:
    """The root of the project file, when it is one Candide reads: as big and as plain as the file of STM32CubeIDE is."""
    try:
        return cube_ide._xml(text, "project file")
    except cube_ide.CubeError as error:
        raise KeilError(str(error)) from error


def _target_of(root: Element) -> tuple[Element, list[str]]:
    """The target the build uses, which is the first, and the names of the others."""
    targets = root.findall("Targets/Target") or list(root.iter("Target"))
    if not targets:
        raise KeilError("The file is not a project of Keil µVision")
    others = [name for one in targets[1:] if (name := _text_of(one, "TargetName"))]
    return targets[0], others


def _text_of(element: Element, path: str) -> str:
    """What an element of the project holds; "" when it is not there."""
    found = element.find(path)
    return "" if found is None else (found.text or "").strip()


def _cpu(cpu_text: str, device: str) -> str:
    """The core of the chip the project is for: cortex-m3 for a Cortex-M3. Raises KeilError for a chip that is no ARM Cortex-M."""
    said = _cputype(cpu_text)
    found = _CORES.get(said.casefold().replace(" ", ""))
    if found is None:
        raise KeilError(f"The project is for a {said or device or 'chip that Candide does not know'}, not an ARM Cortex-M")
    return found


def _cputype(cpu_text: str) -> str:
    found = _CPUTYPE.search(cpu_text)
    return "" if found is None else found[1].strip()


def _floating_point(cpu: str, cpu_text: str, rvds: str) -> tuple[str, str]:
    """The floating point unit the project uses and how it is called: RvdsVP says whether there is one and of which precision, the
    Cpu text says which unit. A core that has none gets none."""
    if cpu not in _WITH_FPU or rvds not in ("2", "3"):
        return "", "soft"
    if rvds == "3" and "FPU3(DFPU)" in cpu_text:
        return "fpv5-d16", "hard"
    if "FPU3(SFPU)" in cpu_text or cpu != "cortex-m4":
        return "fpv5-sp-d16", "hard"
    return "fpv4-sp-d16", "hard"


def _memories(target: Element, cpu_text: str, notes: list[str]) -> tuple[Memory, Memory]:
    """The ROM and the RAM of the project: those the user set when umfTarg says they are, else those the Cpu text names."""
    said = _of_the_cpu(cpu_text)
    scatter = _text_of(target, ".//LDads/ScatterFile")
    if _text_of(target, ".//LDads/umfTarg") == "1":
        said["IROM"] = _set_memory(target, "OCR_RVCT4") or said.get("IROM")
        said["IRAM"] = _set_memory(target, "OCR_RVCT9") or said.get("IRAM")
    elif scatter:
        notes.append(f"The scatter file {scatter} is not read: the memories the chip has are used")
    for kind, name in (("IROM", "ROM"), ("IRAM", "RAM")):
        if said.get(kind) is None:
            raise KeilError(f"The project does not say where its {name} is")
    return said["IROM"], said["IRAM"]


def _of_the_cpu(cpu_text: str) -> dict[str, Memory]:
    """The memories a Cpu text names, IROM for the ROM and IRAM for the RAM, in either of the two writings: a start and a size, or a
    start and the last byte it has."""
    found: dict[str, Memory] = {}
    for which, first, sign, last in _MEMORY.findall(cpu_text):
        start = _number(first)
        size = _number(last) - start + 1 if sign == "-" else _number(last)
        found.setdefault(which, Memory(start, max(size, 0)))
    return found


def _set_memory(target: Element, name: str) -> Memory | None:
    """One memory the user set in the project: its start and its size; None when it is not there or its size is 0."""
    said = target.find(f".//OnChipMemories/{name}")
    if said is None:
        return None
    start, size = _text_of(said, "StartAddress"), _text_of(said, "Size")
    if not start or not size or _number(size) == 0:
        return None
    return Memory(_number(start), _number(size))


def _number(text: str) -> int:
    try:
        return int(text.strip(), 0)
    except ValueError:
        return 0


def _defines(target: Element) -> tuple[str, ...]:
    """The symbols the compiler of C and C++ is given, by the commas and the spaces of the project."""
    return tuple(dict.fromkeys(one for one in _DEFINES.split(_text_of(target, ".//Cads/VariousControls/Define")) if one))


def _family(device: str, defines: tuple[str, ...]) -> tuple[str, ...]:
    """The define that µVision itself makes for a chip of the STM32F1 family, which CMSIS and the projects expect."""
    found = None if any(one.startswith("STM32F10") for one in defines) else _FAMILY.match(device)
    if found is None:
        return defines
    size = "CL" if found[1] in ("105", "107") else _SIZES.get(found[2].upper(), "")
    if not size:
        return defines
    return (*defines, f"STM32F10X_{size}{'_VL' if found[1] == '100' else ''}")


def _includes(target: Element, places: _Places) -> tuple[str, ...]:
    """The folders the project includes, in their order, once each."""
    said = _text_of(target, ".//Cads/VariousControls/IncludePath").split(";")
    return tuple(dict.fromkeys(one for each in said if each.strip() and (one := places.folder(each)) is not None))


def _options_of_arms_compiler(target: Element) -> list[str]:
    """A note for each word of ARM's compiler that would change the program, which GCC is never given."""
    words = _text_of(target, ".//Cads/VariousControls/MiscControls").split()
    return [
        f"{one} is an option of ARM's compiler, and is not passed on"
        for one in dict.fromkeys(words)
        if one not in _SAYING_NOTHING and not one.startswith("-O")
    ]


def _files(target: Element, places: _Places) -> _Files:
    """The sources GCC builds, the names of the libraries that ARM's linker needs, and whether a source is C++."""
    sources: list[str] = []
    libraries: list[str] = []
    cpp = False
    for name, kind, said in _declared_files(target):
        if kind == _LIBRARY:
            libraries.append(f"The library {name} was made for ARM's linker: it is left out")
        elif kind in _SOURCES:
            cpp = cpp or kind == _CPP_SOURCE
            found = places.file(said)
            if found is not None:
                sources.append(found)
    return _Files(sources, libraries, cpp)


def _declared_files(target: Element) -> Iterator[tuple[str, str, str]]:
    """The name, the type and the path of each file the build takes, those a group or a file leaves out gone."""
    for group in target.findall(".//Groups/Group"):
        if _left_out(group, "GroupOption"):
            continue
        for one in group.findall("Files/File"):
            if not _left_out(one, "FileOption"):
                yield _text_of(one, "FileName"), _text_of(one, "FileType"), _text_of(one, "FilePath")


def _left_out(element: Element, option: str) -> bool:
    """Whether a group or a file says that it is not built."""
    return _text_of(element, f"{option}/CommonProperty/IncludeInBuild") == "0"


def _rte_files(root: Element) -> list[str]:
    """The sources of Keil's own packages that the project borrows, as the first instance of each names them."""
    found = []
    for one in root.findall(".//RTE/files/file"):
        if one.get("category") != "source":
            continue
        for instance in one.findall("instance"):
            if instance.get("index", "0") == "0":
                found.append((instance.text or "").strip())
                break
    return found


def _packages(root: Element) -> list[str]:
    """A note for the parts of Keil's own packages that the project uses, which are not in it: CMSIS's core is in every project."""
    used: list[str] = []
    for one in root.findall(".//RTE/components/component"):
        said = (one.get("Cclass", ""), one.get("Cgroup", ""), one.get("Csub", ""))
        name = " ".join(part for part in said if part)
        if name and said[:2] != ("CMSIS", "CORE"):
            used.append(name)
    named = _listed(list(dict.fromkeys(used)), _MOST_PACKAGES)
    return [] if not named else [f"It uses parts of Keil's own packages, which are not in the project: {named}"]


def _slashes(said: str) -> str:
    """A path of the project as `find` takes it."""
    return said.strip().replace("\\", "/")


class _Places:
    """Where the paths of a project are, and those that are not; what is not there is said at most 20 times of each kind."""

    def __init__(self, find: Callable[[str], str | None]):
        self._find = find
        self.not_files: list[str] = []
        self.not_folders: list[str] = []

    def file(self, said: str, noted: bool = True) -> str | None:
        if not said.strip():
            return None
        found = self._find(_slashes(said))
        if found is None and noted and not _OF_A_PACKAGE.search(said):
            self.not_files.append(said)
        return found

    def folder(self, said: str) -> str | None:
        if not said.strip():
            return None
        found = self._find(_slashes(said))
        if found is None:
            self.not_folders.append(said)
        return found

    def notes(self) -> list[str]:
        files = [f"The file {one} is not in the project" for one in dict.fromkeys(self.not_files)]
        folders = [f"The include folder {one} is not in the project" for one in dict.fromkeys(self.not_folders)]
        return [*_capped(files, _MOST), *_capped(folders, _MOST)]


def _capped(said: list[str], most: int) -> list[str]:
    """The first of a list, then how many are left."""
    return [*said[:most], f"and {len(said) - most} more"] if len(said) > most else list(said)


def _listed(said: list[str], most: int) -> str:
    """The names of a list in a sentence: the first of them, then how many are left."""
    return ", ".join(said) if len(said) <= most else f"{', '.join(said[:most])} and {len(said) - most} more"
