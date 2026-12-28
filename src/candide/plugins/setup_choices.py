"""What a project offers whoever sets up a build folder: its options with what they are worth of themselves, and the files that
describe a compiler or a machine. Pure: read from the project's files, before anything is built."""

from __future__ import annotations

import configparser
import dataclasses
import json
import pathlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core.workspace import is_vendored
from candide.plugins.build_model import Option
from candide.plugins.cmake_dependencies import words_of
from candide.plugins.meson_model import options_of

ReadFile = Callable[[str], str | None]  # by its path in the project

_MACHINE_SUFFIXES = (".ini", ".txt", ".cross", ".native", ".in")
OPTIONS_GIVEN = "meson-private/cmd_line.txt"  # in a build folder
_MOST_LOOKED_AT = 300
_SECTION = re.compile(r"^\[(binaries|built-in options|host_machine)\]", re.MULTILINE)
_GIVEN = re.compile(r"\bproject\s*\([^)]*?\bdefault_options\s*:\s*([\[{][^\]}]*)")
_PAIR = re.compile(r"'([\w.]+)=([^']*)'|'([\w.]+)'\s*:\s*'?([^',}\s]*)")
_CROSS_ONLY = re.compile(r"^[ \t]*assert[ \t]*\(\s*meson\.is_cross_build[ \t]*\(", re.MULTILINE)
_TOOLCHAIN = re.compile(r"^\s*set\s*\(\s*(?:CMAKE_SYSTEM_NAME|CMAKE_(?:C|CXX|ASM)_COMPILER)\b", re.MULTILINE | re.IGNORECASE)
_CMAKE_CALL = re.compile(r"^[ \t]*(option|set|set_property)[ \t]*\(", re.MULTILINE | re.IGNORECASE)
_ASKS = r"\b(?:dependency|find_library|find_installation|find_package|find_dependency|pkg_check_modules|pkg_search_module)\s*\("
_ON = ("ON", "YES", "TRUE", "Y", "1")
_SHOWN_TYPES = {"BOOL": "boolean", "STRING": "string", "PATH": "string", "FILEPATH": "string"}


@dataclass(frozen=True)
class SetupChoices:
    options: tuple[Option, ...] = ()
    native_files: tuple[str, ...] = ()  # Meson's, for a compiler of this machine
    cross_files: tuple[str, ...] = ()  # Meson's, for another machine; CMake's toolchain files
    presets: tuple[str, ...] = ()  # CMake's
    sources: tuple[str, ...] = ()  # the folders that can be set up, "." for the top
    preset: str = ""  # the one to begin with: it brings the compiler the project is made for
    cross: str = ""  # the cross file to begin with: Meson refuses the project without one


def meson_options(introspected: str, build_file: str = "") -> tuple[Option, ...]:
    """Of what `meson introspect --buildoptions meson.build` prints, which leaves out the values that project() gives them."""
    try:
        said = json.loads(introspected)
    except ValueError:
        return ()
    given = _given(build_file)
    return tuple(_worth(option, given.get(option.name)) for option in options_of(said if isinstance(said, list) else []))


def options_given(command_line: str) -> dict[str, str]:
    """Those the user chose for a folder, as Meson keeps them in OPTIONS_GIVEN."""
    kept = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    kept.optionxform = str
    try:
        kept.read_string(command_line)
    except configparser.Error:
        return {}
    return dict(kept["options"]) if kept.has_section("options") else {}


def _given(build_file: str) -> dict[str, str]:
    """simplify: as written in project(): a value made by an expression is not known."""
    found = _GIVEN.search(build_file)
    pairs = _PAIR.findall(found.group(1)) if found else []
    return {in_list or in_dict: value or other for in_list, value, in_dict, other in pairs}


def _worth(option: Option, said: str | None) -> Option:
    if said is None or option.type == "array":
        return option
    value = said == "true" if option.type == "boolean" else int(said) if option.type == "integer" and said.isdecimal() else said
    return dataclasses.replace(option, value=value)


def machine_files(paths: Iterable[str], read: ReadFile) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The native ones and the cross ones: a cross one names the machine it is for."""
    native, cross = [], []
    for path in _looked_at(paths, _MACHINE_SUFFIXES):
        sections = set(_SECTION.findall(read(path) or ""))
        if sections:
            (cross if "host_machine" in sections else native).append(path)
    return tuple(native), tuple(cross)


def cross_to_begin_with(build_file: str, cross_files: tuple[str, ...]) -> str:
    """The project's one, when its meson.build stops unless it is given one."""
    return cross_files[0] if len(cross_files) == 1 and _CROSS_ONLY.search(build_file) else ""


def toolchain_files(paths: Iterable[str], read: ReadFile) -> tuple[str, ...]:
    return tuple(path for path in _looked_at(paths, (".cmake",)) if _TOOLCHAIN.search(read(path) or ""))


def _looked_at(paths: Iterable[str], suffixes: tuple[str, ...]) -> list[str]:
    ours = (path for path in paths if path.endswith(suffixes) and not path.startswith(("subprojects/", "third_party/", "external/", "vendor/")))
    return sorted(ours, key=lambda path: (path.count("/"), path))[:_MOST_LOOKED_AT]


def asks_for(library: str, paths: Iterable[str], read: ReadFile) -> tuple[str, int] | None:
    """The first line of the build files, 0-based, that looks for the library: dependency('fmt'), find_package(fmt)."""
    call = re.compile(_ASKS + rf"[^()]*?(?<![\w.+-]){re.escape(library)}(?![\w.+-])", re.IGNORECASE)
    for path in sorted(paths, key=lambda path: (is_vendored(path), path.count("/"), path)):
        if pathlib.PurePath(path).name in ("meson.build", "CMakeLists.txt") or path.endswith(".cmake"):
            text = read(path) or ""
            if found := next((found for found in call.finditer(text) if "#" not in text[text.rfind("\n", 0, found.start()) + 1 : found.start()]), None):
                return path, text.count("\n", 0, found.start())
    return None


def cmake_options(paths: Iterable[str], read: ReadFile) -> tuple[Option, ...]:
    """Those the project's CMake files declare. simplify: from their text: one made in a loop or by a function is not seen until
    CMake has run."""
    found: dict[str, Option] = {}
    choices: dict[str, tuple[str, ...]] = {}
    for path in paths:
        if pathlib.PurePath(path).name == "CMakeLists.txt" or path.endswith(".cmake"):
            text = read(path) or ""
            for call in _CMAKE_CALL.finditer(text):
                words = words_of(text, call.end())
                if option := _option(call.group(1).lower(), words):
                    found.setdefault(option.name, option)
                elif words[:1] == ["CACHE"] and "STRINGS" in words:
                    choices[words[1]] = tuple(words[words.index("STRINGS") + 1 :])
    return tuple(_with_choices(option, choices.get(option.name, ())) for option in found.values())


def _option(call: str, words: list[str]) -> Option | None:
    if not words or "$" in words[0]:
        return None
    if call == "option":
        about = words[1] if len(words) > 1 else ""
        return Option(words[0], "user", "boolean", len(words) > 2 and words[2].upper() in _ON, description=about)
    if call == "set" and "CACHE" in words[2:-1]:
        at = words.index("CACHE", 2)
        kind = _SHOWN_TYPES.get(words[at + 1].upper())
        value = ";".join(words[1:at])
        about = words[at + 2] if len(words) > at + 2 else ""
        return Option(words[0], "user", kind, value.upper() in _ON if kind == "boolean" else value, description=about) if kind else None
    return None


def _with_choices(option: Option, choices: tuple[str, ...]) -> Option:
    return Option(option.name, option.section, "combo", option.value, choices, option.description) if choices else option
