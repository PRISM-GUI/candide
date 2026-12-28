"""Reading the two files of a STM32CubeIDE project — its .cproject and its .project — into what a CMake build needs.
Pure: the two texts come in, a CubeProject goes out."""

from __future__ import annotations

import fnmatch
import posixpath
import re
import shlex
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

Element = ElementTree.Element
Options = dict[str, Element]
Entries = list[tuple[str, tuple[str, ...]]]

OPTIONS = "com.st.stm32cube.ide.mcu.gnu.managedbuild."  # what every option of the IDE is named with
_TOO_BIG = 8 << 20
_REFUSED = ("<!DOCTYPE", "<!ENTITY")
_SOURCES = (".c", ".cc", ".cpp", ".cxx", ".s", ".S")
_WHOLE = ("build", "build-*", "cmake")  # the folders of a build, never sources
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+-]*")
_MOST_LINKS, _MOST_LEFT_OUT, _MOST_PARTS = 5_000, 2_000, 30  # a project of ST's has 200, 50 and 10
_DRIVE = re.compile(r"[A-Za-z]:")
_PARENT = re.compile(r"PARENT-(\d{1,2})-PROJECT_LOC(?:/(.*))?$")
_LOCAL = re.compile(r"PROJECT_LOC(?:/(.*))?$")
_TWO_CORES = ("STM32H745", "STM32H747", "STM32H755", "STM32H757")  # one chip, a Cortex-M7 and a Cortex-M4
_CORES = {
    "C0": "cortex-m0plus",
    "F0": "cortex-m0",
    "G0": "cortex-m0plus",
    "L0": "cortex-m0plus",
    "U0": "cortex-m0plus",
    "WL3": "cortex-m0plus",
    "F1": "cortex-m3",
    "L1": "cortex-m3",
    "F2": "cortex-m3",
    "F3": "cortex-m4",
    "F4": "cortex-m4",
    "G4": "cortex-m4",
    "L4": "cortex-m4",
    "WB": "cortex-m4",
    "WL": "cortex-m4",
    "F7": "cortex-m7",
    "H7": "cortex-m7",
    "L5": "cortex-m33",
    "U5": "cortex-m33",
    "U3": "cortex-m33",
    "H5": "cortex-m33",
    "WBA": "cortex-m33",
    "N6": "cortex-m55",
}


class _Around(NamedTuple):
    """What the paths of a project are read with."""

    name: str
    cpp: bool
    is_there: Callable[[str], bool]


class CubeError(ValueError):
    """Not a project of STM32CubeIDE, or a file of one that Candide does not read; the message says why."""


@dataclass(frozen=True)
class Compiler:
    """What one compiler says: the symbols it defines, the folders it includes, its other flags, the standard of its
    language and how much it optimizes."""

    defines: tuple[str, ...] = ()
    includes: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()
    standard: str = ""
    level: str = ""


@dataclass(frozen=True)
class Linker:
    """What the linker says: its script, its other flags, the libraries it adds and the folders they are in."""

    script: str = ""
    flags: tuple[str, ...] = ()
    libraries: tuple[str, ...] = ()
    directories: tuple[str, ...] = ()
    gc_sections: bool = True
    systemcalls: str = "nosys"


@dataclass(frozen=True)
class Settings:
    """One configuration of the project, Debug for instance: what each of its tools says."""

    name: str = ""
    c: Compiler = Compiler()
    cxx: Compiler = Compiler()
    asm: Compiler = Compiler()
    link: Linker = Linker()


@dataclass(frozen=True)
class Sources:
    """The folders whose sources are built ("" is the whole project), the files linked from elsewhere, and what the
    entries leave out, files and folders apart."""

    folders: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    excluded_files: tuple[str, ...] = ()
    excluded_folders: tuple[str, ...] = ()


@dataclass(frozen=True)
class CubeProject:
    """A project of STM32CubeIDE, as its two files say it: its chip, the settings of its configurations, its sources,
    and what was left out of them."""

    name: str
    chip: str
    cpu: str
    debug: Settings = Settings()
    release: Settings | None = None
    cpp: bool = False
    fpu: str = ""
    floatabi: str = "soft"
    nano: bool = True
    printf_float: bool = False
    scanf_float: bool = False
    hex: bool = False
    binary: bool = False
    sources: Sources = Sources()
    unread: tuple[str, ...] = ()


def read_cube_project(cproject: str, project: str, is_there: Callable[[str], bool] = lambda path: False) -> CubeProject:
    """What the two files of a STM32CubeIDE project say. `is_there`: whether the project has this path, for one written as on the computer of
    who made it. Raises CubeError when they are not such a project's."""
    root, said = _xml(cproject, ".cproject"), _xml(project, ".project")
    if not _is_cube_ide(root):
        raise CubeError("Only projects of STM32CubeIDE are read")
    configurations = _configurations(root)
    debug_name, debug = _chosen(configurations)
    release = _other(configurations, debug_name)
    told: list[str] = []
    around = _Around(_text(said.find("name")), _is_cpp(said), is_there)
    options = _options(_tool_chain(debug, told))
    told += _others_told(configurations, debug_name, release)
    entries = _entries(debug)
    files, folders = _links(said, entries, told)
    later = None if release is None else _later(release, around)
    chip, fpu = _value(options, "option.target_mcu"), _fpu(options)
    settings = _settings(debug, options, told, "o0", around)
    if later is not None:
        told += _only_debugs(settings, later, entries == _entries(release[1]))
    return CubeProject(
        name=around.name,
        chip=chip,
        cpu=_cpu(chip, fpu),
        cpp=around.cpp,
        debug=settings,
        release=later,
        fpu=fpu,
        floatabi=_floatabi(options),
        nano=_nano(options),
        sources=_sources(entries, configurations, files, folders),
        printf_float=_yes(options, "option.nanoprintffloat"),
        scanf_float=_yes(options, "option.nanoscanffloat"),
        hex=_yes(options, "option.converthex"),
        binary=_yes(options, "option.convertbinary"),
        unread=tuple(told),
    )


def _xml(text: str, which: str) -> Element:
    """The root of one of the two files, when it is one Candide reads."""
    if len(text) > _TOO_BIG:
        raise CubeError(f"The {which} is over 8 MB, and is not read")
    for refused in _REFUSED:
        if refused in text:
            raise CubeError(f"The {which} holds {refused}, and is not read")
    try:
        return ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError) as error:
        raise CubeError(f"The {which} is not XML, and is not read") from error


def _text(element: Element | None) -> str:
    """What an element holds; "" when it is missing."""
    return "" if element is None else (element.text or "").strip()


def _is_cube_ide(root: Element) -> bool:
    """Whether the options are the IDE's: those of another Eclipse toolchain, SW4STM32's for instance, have other names."""
    return any(option.get("superClass", "").startswith(OPTIONS) for option in root.iter("option"))


def _is_cpp(project: Element) -> bool:
    """Whether the .project says the project is written in C++."""
    return any(_text(nature) == "org.eclipse.cdt.core.ccnature" for nature in project.iter("nature"))


def _configurations(root: Element) -> list[tuple[str, Element]]:
    """Each configuration of the .cproject by its name, with the element that holds what it says."""
    found = []
    for element in root.iter("cconfiguration"):
        configuration = element.find(".//configuration")
        if configuration is not None and configuration.get("name"):
            found.append((configuration.get("name", ""), configuration))
    return found


def _chosen(configurations: list[tuple[str, Element]]) -> tuple[str, Element]:
    """The configuration the build uses: the first named …Debug, else the first."""
    if not configurations:
        raise CubeError("The .cproject holds no configuration")
    return next((one for one in configurations if one[0].endswith("Debug")), configurations[0])


def _other(configurations: list[tuple[str, Element]], debug_name: str) -> tuple[str, Element] | None:
    """The configuration with the same name but Release, when the project has one."""
    if not debug_name.endswith("Debug"):
        return None
    wanted = f"{debug_name[: -len('Debug')]}Release"
    return next((one for one in configurations if one[0] == wanted), None)


def _others_told(configurations: list[tuple[str, Element]], debug_name: str, release: tuple[str, Element] | None) -> list[str]:
    """A sentence for the configurations the build does not use."""
    used = {debug_name} if release is None else {debug_name, release[0]}
    others = [name for name, _ in configurations if name not in used]
    return [] if not others else [f"The other configurations ({', '.join(others)}) are left out"]


def _only_debugs(debug: Settings, release: Settings, same_sources: bool) -> list[str]:
    """A sentence for what the two configurations say otherwise, but for the definitions and the optimization, which each keeps."""
    tools = ((debug.c, release.c), (debug.cxx, release.cxx), (debug.asm, release.asm))
    differ = {
        "source folders": not same_sources,
        "include folders": any(one.includes != other.includes for one, other in tools),
        "flags": any(one.flags != other.flags or one.standard != other.standard for one, other in tools) or debug.link.flags != release.link.flags,
        "linker scripts": debug.link.script != release.link.script,
        "libraries": (debug.link.libraries, debug.link.directories) != (release.link.libraries, release.link.directories),
    }
    return [f"The {what} of {release.name} are not those of {debug.name}, which are used for both" for what, differs in differ.items() if differs]


def _later(release: tuple[str, Element], around: _Around) -> Settings:
    """The settings of the Release configuration, which are only asked for the definitions it keeps apart."""
    return _settings(release[1], _options(_tool_chain(release[1], [])), [], "os", around)


def _tool_chain(configuration: Element, told: list[str]) -> Element | None:
    """The tools of the project's own folder, the folderInfo whose resourcePath is empty. A folder whose settings are
    its own has some the build cannot use, which is said."""
    folders = list(configuration.iter("folderInfo"))
    for folder in folders:
        if folder.get("resourcePath"):
            told.append(f"The settings of its own for {folder.get('resourcePath')} are left out")
    return next((chain for folder in folders if not folder.get("resourcePath") and (chain := folder.find("toolChain")) is not None), None)


def _options(chain: Element | None) -> Options:
    """Every option of the tool chain and of its tools by its superClass, which says what it is."""
    return {} if chain is None else {option.get("superClass", ""): option for option in chain.iter("option")}


def _value(options: Options, name: str, usual: str = "") -> str:
    """What an option says, or `usual` when the project has none."""
    option = options.get(OPTIONS + name)
    return usual if option is None else option.get("value", usual)


def _words(options: Options, name: str) -> tuple[str, ...]:
    """The values of a list option, in their order, the empty ones gone."""
    option = options.get(OPTIONS + name)
    return () if option is None else tuple(item.get("value", "") for item in option.iter("listOptionValue") if item.get("value"))


def _flags(options: Options, name: str) -> tuple[str, ...]:
    """The flags of a list option: the IDE has a shell read them, so one value may hold several."""
    return tuple(flag for said in _words(options, name) for flag in _of_the_shell(said))


def _of_the_shell(said: str) -> list[str]:
    try:
        return shlex.split(said)
    except ValueError:  # a quote is not closed
        return [said]


def _last(value: str) -> str:
    """The word a value ends with: fpv4-sp-d16 for com…option.fpu.value.fpv4-sp-d16; "" for what is no word."""
    word = value.rpartition(".")[2]
    return word if _WORD.fullmatch(word) else ""


def _yes(options: Options, name: str) -> bool:
    return _value(options, name) == "true"


def _fpu(options: Options) -> str:
    """The floating point unit of the chip, "" when it has none."""
    word = _last(_value(options, "option.fpu"))
    return "" if word == "none" else word


def _floatabi(options: Options) -> str:
    return _last(_value(options, "option.floatabi")) or "soft"


def _nano(options: Options) -> bool:
    """Whether the project builds against the small C library, which it does unless the standard one is asked for."""
    return not _value(options, "option.runtimelibrary_c").endswith("standard_c")


def _standard(word: str) -> str:
    """The name GCC takes for the standard of a language: gnupp17 is gnu++17."""
    return f"gnu++{word[len('gnupp') :]}" if word.startswith("gnupp") else word


def _settings(configuration: Element, options: Options, told: list[str], usual_level: str, around: _Around) -> Settings:
    """What one configuration says of each of its tools. `usual_level`: what it optimizes at when it says nothing."""
    return Settings(
        configuration.get("name", ""),
        c=_compiler(options, "c.compiler", "gnu11", usual_level, told, around),
        cxx=_compiler(options, "cpp.compiler", "gnu++14", usual_level, told, around),
        asm=_compiler(options, "assembler", "", "", told, around),
        link=_linker(options, around.cpp, told, around),
    )


def _compiler(options: Options, tool: str, usual_standard: str, usual_level: str, told: list[str], around: _Around) -> Compiler:
    """What one compiler says: its symbols, its folders, its flags, and the standard and optimization of its language."""
    return Compiler(
        defines=_words(options, f"tool.{tool}.option.definedsymbols"),
        includes=_places(_words(options, f"tool.{tool}.option.includepaths"), "include folder", told, around),
        flags=_flags(options, f"tool.{tool}.option.otherflags"),
        standard=_standard(_last(_value(options, f"tool.{tool}.option.languagestandard"))) or usual_standard,
        level=_last(_value(options, f"tool.{tool}.option.optimization.level")) or usual_level,
    )


def _linker(options: Options, cpp: bool, told: list[str], around: _Around) -> Linker:
    """What the linker says: the one of the project's language, whose script the other one's stands in for when it has none."""
    tool = "cpp" if cpp else "c"
    script = _script(options, tool, told, around) or _script(options, "c" if cpp else "cpp", [], around)
    return Linker(
        script=script,
        flags=_flags(options, f"tool.{tool}.linker.option.otherflags"),
        libraries=_words(options, f"tool.{tool}.linker.option.libraries"),
        directories=_places(_words(options, f"tool.{tool}.linker.option.directories"), "library folder", told, around),
        gc_sections=_value(options, f"tool.{tool}.linker.option.gcsections", "true") != "false",
        systemcalls=_systemcalls(options, tool),
    )


def _script(options: Options, tool: str, told: list[str], around: _Around) -> str:
    """The linker script of one linker, "" when it says none or when it is not on this computer."""
    return _place(_value(options, f"tool.{tool}.linker.option.script"), "linker script", told, around) or ""


def _systemcalls(options: Options, tool: str) -> str:
    """The file of the C library's own calls: nosys when the project says nothing, "" when it asks for the system's."""
    word = _last(_value(options, f"tool.{tool}.linker.option.systemcalls")) or "nosys"
    return "" if word == "none" else word


def _places(paths: tuple[str, ...], kind: str, told: list[str], around: _Around) -> tuple[str, ...]:
    """The paths of the project it names, once each, in their order."""
    return tuple(dict.fromkeys(found for path in paths if (found := _place(path, kind, told, around)) is not None))


def _place(text: str, kind: str, told: list[str], around: _Around) -> str | None:
    """The path of the project a path of the IDE names, "" for the project's own folder; None, and said, when it is elsewhere."""
    found, why = _translated(text, around)
    if why:
        told.append(f"The {kind} {text.strip()} is {why}")
    return found


def _translated(text: str, around: _Around) -> tuple[str | None, str]:
    """The path of the project a path of the IDE names, from its own folder, None when it is elsewhere; and what to say of it when that is not sure."""
    said = text.strip().strip("\"'").replace("\\", "/").replace("${ProjName}", around.name)
    if not said:
        return "", ""
    if (inside := _variable(said, "ProjDirPath")) is not None:
        return inside.lstrip("/"), ""
    if (inside := _variable(said, "workspace_loc")) is not None:
        project_name, _, rest = inside.lstrip("/").partition("/")
        return (rest, "") if project_name == around.name else _taken_for(_tail_there(rest, 1, around), "in another project of the workspace")
    if "${" in said:
        return None, "not a path Candide knows"
    if said.startswith("/") or _DRIVE.match(said):
        return _taken_for(_tail_there(said, 2, around), "on another computer")
    return _from_build(said), ""


def _taken_for(found: str | None, why: str) -> tuple[str | None, str]:
    return found, why if found is None else f"{why}: {found} is taken for it"


def _tail_there(said: str, least: int, around: _Around) -> str | None:
    """The longest end of a path that the project has, of `least` folders or more: C:/Users/me/firmware/Drivers/Inc is Drivers/Inc."""
    parts = said.split("/")[-_MOST_PARTS:]
    ends = ("/".join(parts[index:]) for index in range(len(parts) - least + 1))
    return next((end for end in ends if end and ".." not in end and not end.startswith("/") and around.is_there(end)), None)


def _variable(said: str, name: str) -> str | None:
    """What a ${name} or a ${name:…} of a path holds, with what comes after it; None when the path begins with neither."""
    head = f"${{{name}"
    rest = said[len(head) :] if said.startswith(head) else ""
    if not rest or rest[0] not in "}:":
        return None
    inside, closed, after = rest.partition("}")
    return inside.lstrip(":") + after if closed else None


def _from_build(said: str) -> str:
    """The path from the project's folder of a path from the build folder: ../Core/Inc is Core/Inc, ../../Inc is ../Inc."""
    found = posixpath.normpath(posixpath.join("Debug", said))
    return "" if found == "." else found


def _slashes(said: str) -> str:
    """A path of the IDE with the slashes CMake takes, without the quotes Eclipse puts around some."""
    return said.strip().strip("\"'").replace("\\", "/")


def _entries(configuration: Element) -> Entries:
    """The source folders of the project ("" is all of it) and what each entry leaves out."""
    said = configuration.find("sourceEntries")
    entries = [
        (_slashes(entry.get("name", "")).strip("/"), tuple(one for one in entry.get("excluding", "").split("|") if one))
        for entry in ([] if said is None else said.iter("entry"))
        if entry.get("kind", "sourcePath") == "sourcePath"
    ]
    if max(len(entries), sum(len(excluding) for _, excluding in entries)) > _MOST_LEFT_OUT:
        raise CubeError(f"The project has more than {_MOST_LEFT_OUT} source folders, or paths left out of them")
    return entries or [("", ())]


def _links(project: Element, entries: Entries, told: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The files the project borrows and the folders it globs elsewhere, by their places from its own folder. A link the
    build does not look into, by the name it has in the project, is nothing."""
    files: list[str] = []
    folders: list[str] = []
    for name, kind, place in _said_links(project, told):
        if not _in_sources(name, entries) or _excluded_from(name, entries):
            continue
        if kind == "2":
            folders.append(place)
        elif name.endswith(_SOURCES):
            files.append(place)
    return tuple(files), tuple(folders)


def _said_links(project: Element, told: list[str]):
    """Each link of the .project by the name it has there, its type and the place it points to; virtual ones are nothing."""
    links = list(project.iter("link"))
    if len(links) > _MOST_LINKS:
        raise CubeError(f"The project has more than {_MOST_LINKS} linked files")
    for link in links:
        name, uri = _text(link.find("name")), _text(link.find("locationURI"))
        if uri == "virtual:/virtual":
            continue
        place = _linked_place(uri)
        if place is None:
            told.append(f"The link {name} is left out: Candide does not know where {uri} is")
            continue
        yield name, _text(link.find("type")), place


def _linked_place(uri: str) -> str | None:
    """Where a link points, from the project's folder: PARENT-6-PROJECT_LOC/Drivers/x.c is ../../../../../../Drivers/x.c."""
    said = uri.strip().replace("\\", "/")
    if (up := _PARENT.match(said)) is not None:
        return posixpath.normpath(posixpath.join(*([".."] * int(up[1])), up[2] or ""))
    if (here := _LOCAL.match(said)) is not None:
        return posixpath.normpath(here[1] or ".")
    return None


def _in_sources(name: str, entries: Entries) -> bool:
    """Whether the build looks into what a link names, by the source folders of the project."""
    folders = [folder for folder, _ in entries]
    return "" in folders or any(name == folder or name.startswith(f"{folder}/") for folder in folders)


def _excluded_from(name: str, entries: Entries) -> bool:
    """Whether what an entry leaves out takes what a link names out of the build."""
    return any(_matches(name, _joined(folder, one)) for folder, excluding in entries for one in excluding)


def _matches(path: str, pattern: str) -> bool:
    """Whether a pattern names a path, or one of the folders above it: * stays in one folder, ** goes through them."""
    wanted, reached = pattern.split("/"), {0}
    for name in path.split("/"):
        waiting = {at + skipped for at in reached for skipped in range(_any_number(wanted, at) + 1)}
        reached = {at + 1 for at in waiting if at < len(wanted) and wanted[at] != "**" and fnmatch.fnmatchcase(name, wanted[at].replace("[", "[[]"))}
        reached |= {at for at in waiting if at < len(wanted) and wanted[at] == "**"}
        if any(at + _any_number(wanted, at) == len(wanted) for at in reached):
            return True
    return False


def _any_number(wanted: list[str], at: int) -> int:
    """How many ** follow each other from there: each may stand for no folder."""
    return next((count for count, one in enumerate(wanted[at:]) if one != "**"), len(wanted) - at)


def _joined(folder: str, one: str) -> str:
    """A path of an entry's excluding, from the project's own folder."""
    return posixpath.normpath(posixpath.join(folder, _slashes(one))) if folder else posixpath.normpath(_slashes(one))


def _sources(entries: Entries, configurations: list[tuple[str, Element]], files: tuple[str, ...], folders: tuple[str, ...]) -> Sources:
    """The folders whose sources the build globs, the files it takes one by one, and what it leaves out."""
    excluded_files, excluded_folders = _excluded(entries, [name for name, _ in configurations])
    return Sources(
        folders=tuple(dict.fromkeys([*(folder for folder, _ in entries), *folders])),
        files=files,
        excluded_files=excluded_files,
        excluded_folders=excluded_folders,
    )


def _excluded(entries: Entries, names: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What the entries leave out, files and folders apart: a path that ends as a source names a file. The whole project
    as the source folder holds the folders of the configurations and of the builds too, which are no sources."""
    found: list[tuple[str, bool]] = []
    for folder, excluding in entries:
        for one in excluding:
            path = _joined(folder, one)
            found.append((path, path.endswith(_SOURCES)))
    if any(not folder for folder, _ in entries):
        found += [(name, False) for name in [*names, *_WHOLE]]
    return (
        tuple(dict.fromkeys(path for path, file in found if file)),
        tuple(dict.fromkeys(path for path, file in found if not file)),
    )


def _cpu(chip: str, fpu: str = "") -> str:
    """The core of a chip, by its name: cortex-m4 for an STM32F407. Raises CubeError for a chip Candide does not know."""
    if not chip:
        raise CubeError("The project names no chip")
    found = max((token for token in _CORES if chip.startswith(f"STM32{token}")), key=len, default="")
    if not found:
        raise CubeError(f"The core of the {chip} is not known")
    if found == "H7" and chip.startswith(_TWO_CORES) and fpu == "fpv4-sp-d16":
        return "cortex-m4"  # the small one of the chips that have two
    return _CORES[found]
