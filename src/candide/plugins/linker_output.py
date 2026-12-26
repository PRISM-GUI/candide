"""What a linker says is missing or there twice, as GNU ld, gold, lld, mold, Apple's and Microsoft's write it. Pure."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Place:
    """As the linker names it: `file` a path or its last part, `line` from 1; "" and 0 for what it does not say."""

    file: str = ""
    line: int = 0
    object: str = ""  # the compiled file
    function: str = ""


@dataclass(frozen=True)
class LinkError:
    message: str
    symbol: str = ""  # that is missing, or there twice
    places: tuple[Place, ...] = ()  # where it is used, or each of its definitions
    program: str = ""  # what was being linked, when ninja says it
    is_missing: bool = False


_LINKER = re.compile(r"^(?:[A-Za-z]:)?[^:]*\b(?:ld|mold)(?:[.-]\w+)*:\s*")
_FAILED = re.compile(r"^FAILED: (?:\[code=\d+\] )?(\S+)")
_IN_FUNCTION = re.compile(r"^(?P<object>.+): [Ii]n function [`'](?P<function>.+)':$")
_WHERE = re.compile(
    r"^(?:(?P<object>.*?(?:\.o|\.obj|\.lo|\.a\([^)]*\)|\.so[\d.]*)(?: \([^)]*\))?)(?=:|$):?)?"
    r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:(]*)(?::(?P<line>\d+))?:?(?:\([^)]*\))?$"
)
_UNDEFINED = re.compile(r"^(?P<where>.*?):? undefined reference to [`'](?P<symbol>.+)'$")
_TWICE = re.compile(r"^(?P<where>.*?):? multiple definition of [`'](?P<symbol>.+)'; (?P<other>.+): first defined here$")
_OVERFLOWS = re.compile(r"^region [`'](?P<region>.+)' overflowed by (?P<bytes>\d+) bytes$")
_NO_LIBRARY = re.compile(r"^(?:error: |fatal: )?(?:cannot find -l|unable to find library -l|library not found: |library not found for -l|library ')(?P<name>[\w.+-]+)")
_NO_FILE = re.compile(r"^(?:error: )?cannot (?:find|open)(?: linker script file)? (?P<name>[^-:][^:]*)(?::.*)?$")
_SCRIPT = re.compile(r"^(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:]+):(?P<line>\d+): (?P<said>(?:syntax error|undefined symbol|undefined MEMORY|.*parse error).*)$")
# lld and mold: the symbol, then its places below, ">>> referenced by a.cpp:4 (/p/a.cpp:4)" and ">>>    a.o:(main)".
_LLD = re.compile(r"^error: (?P<what>undefined|duplicate) symbol: (?P<symbol>.+)$")
_LLD_PLACE = re.compile(r"^>>> (?:referenced by|defined at) (?P<name>[^:()]+?)(?::(?P<line>\d+))?(?: \((?P<path>.+):\d+\))?$")
_LLD_OBJECT = re.compile(r"^>>>\s{3,}(?P<object>.+?):\((?P<function>.+)\)$")
_MOLD_TWICE = re.compile(r"^(?P<one>.+\.o\)?): (?P<other>.+\.o\)?): (?P<symbol>.+)$")
# Apple's: '  "_f", referenced from:' then '      _main in a.o'.
_APPLE = re.compile(r'^  "(?P<symbol>.+)", referenced from:$')
_APPLE_USE = re.compile(r"^      (?P<function>.+) in (?P<object>\S+)$")
_APPLE_TWICE = re.compile(r"^duplicate symbol '(?P<symbol>.+)' in:$")
_APPLE_OBJECT = re.compile(r"^    (?P<object>\S.*)$")
_MICROSOFT = re.compile(r"^(?P<object>.+?) : (?:fatal )?error LNK(?P<code>\d+): (?P<said>.+)$")
_MICROSOFT_MISSING = re.compile(r'^unresolved external symbol (?P<symbol>".+?"|\S+)(?: \(\S+\))?(?: referenced in function (?P<function>".+?"|\S+))?')
_MICROSOFT_TWICE = re.compile(r'^(?P<symbol>".+?"|\S+)(?: \(\S+\))? already defined in (?P<other>.+)$')
_MICROSOFT_FILE = re.compile(r"^cannot open (?:input )?file '(?P<name>.+)'")
# What newlib, the C library of most compilers for microcontrollers, leaves to the project.
_LEFT_TO_THE_BOARD = {"_exit", "_sbrk", "_write", "_read", "_close", "_lseek", "_fstat", "_isatty", "_kill", "_getpid"}


def link_errors(lines: Iterable[str]) -> list[LinkError]:
    """One for each symbol, with all the places that use it."""
    found: dict[tuple[str, str], LinkError] = {}
    for error in _each(iter(lines)):
        key = (error.message, "" if error.symbol else error.program)
        before = found.get(key)
        places = error.places if before is None else tuple(dict.fromkeys([*before.places, *error.places]))
        found[key] = replace(before or error, places=places)
    return list(found.values())


def _each(lines: Iterator[str]) -> Iterator[LinkError]:
    program, inside, asked = "", Place(), None
    for line in lines:
        if failed := _FAILED.match(line):
            program, inside, asked = failed[1], Place(), None
            continue
        if asked is not None:  # the places under what lld, mold or Apple's said
            if (place := _listed(line)) is not None:
                asked = replace(asked, places=_joined(asked.places, place))
                continue
            if line.startswith(">>>") or line.startswith("  NOTE"):
                continue
            yield asked
            asked = None
        said = _LINKER.sub("", line, count=1)
        if function := _IN_FUNCTION.match(said):
            inside = Place("", 0, function["object"], function["function"])
        elif (asked := _starts_a_list(line, said, program)) is None and (error := _in_one_line(line, said, inside, program)) is not None:
            yield error
    if asked is not None:
        yield asked


def _in_one_line(line: str, said: str, inside: Place, program: str) -> LinkError | None:
    if missing := _UNDEFINED.match(said):
        return _lacks(missing["symbol"], (_where(missing["where"], inside),), program)
    if twice := _TWICE.match(said):
        return _has_twice(twice["symbol"], (_where(twice["where"], inside), _where(twice["other"], Place())), program)
    if said == line:
        return _microsofts(line, program)  # not a linker's line, but for those that do not say their name
    if over := _OVERFLOWS.match(said):
        return LinkError(f"the program does not fit in {over['region']}: {int(over['bytes']):,} bytes too many", program=program)
    if library := _NO_LIBRARY.match(said):
        return LinkError(f"cannot find the library {library['name']} (-l{library['name']})", program=program)
    if script := _SCRIPT.match(said):
        return LinkError(f"linker script: {script['said']}", places=(Place(script["file"], int(script["line"])),), program=program)
    if file := _NO_FILE.match(said):
        return LinkError(f"cannot find {file['name']}, which the program is linked with", program=program)
    return None


def _starts_a_list(line: str, said: str, program: str) -> LinkError | None:
    if apple := _APPLE.match(line):
        return _lacks(_apples(apple["symbol"]), (), program)
    if apple := _APPLE_TWICE.match(line):
        return _has_twice(_apples(apple["symbol"]), (), program)
    if (lld := _LLD.match(said)) is None or said == line:
        return None
    if lld["what"] == "undefined":
        return _lacks(lld["symbol"], (), program)
    if mold := _MOLD_TWICE.match(lld["symbol"]):
        return _has_twice(mold["symbol"], (Place(object=mold["one"]), Place(object=mold["other"])), program)
    return _has_twice(lld["symbol"], (), program)


def _listed(line: str) -> Place | None:
    if place := _LLD_PLACE.match(line):
        return Place(place["path"] or place["name"], int(place["line"] or 0))
    if made := _LLD_OBJECT.match(line) or _APPLE_USE.match(line):
        return Place("", 0, made["object"], _apples(made["function"]))
    if made := _APPLE_OBJECT.match(line):
        return Place("", 0, made["object"])
    return None


def _joined(places: tuple[Place, ...], new: Place) -> tuple[Place, ...]:
    """lld says the object under the source it was made of."""
    if new.object and not new.file and places and places[-1].file and not places[-1].object:
        return (*places[:-1], Place(places[-1].file, places[-1].line, new.object, new.function))
    return (*places, new)


def _where(said: str, inside: Place) -> Place:
    found = _WHERE.match(said)
    if found is None:
        return inside
    return Place(found["file"], int(found["line"] or 0), found["object"] or inside.object, inside.function)


def _microsofts(line: str, program: str) -> LinkError | None:
    if (said := _MICROSOFT.match(line)) is None:
        return None
    made = Place(object=said["object"])
    if missing := _MICROSOFT_MISSING.match(said["said"]):
        return _lacks(_undecorated(missing["symbol"]), (Place(object=said["object"], function=_undecorated(missing["function"] or "")),), program)
    if twice := _MICROSOFT_TWICE.match(said["said"]):
        return _has_twice(_undecorated(twice["symbol"]), (made, Place(object=twice["other"])), program)
    if file := _MICROSOFT_FILE.match(said["said"]):
        return LinkError(f"cannot find {file['name']}, which the program is linked with", program=program)
    return None  # as LNK1120, which counts the others


def _undecorated(symbol: str) -> str:
    """'"public: int __cdecl app::twice(int)"' is app::twice(int)."""
    return re.sub(r"^.*\b__(?:cdecl|thiscall|stdcall|vectorcall|fastcall) ", "", symbol.strip('"'))


def _apples(symbol: str) -> str:
    return symbol[1:] if re.fullmatch(r"_\w+", symbol) else symbol  # of C


def _lacks(symbol: str, places: tuple[Place, ...], program: str) -> LinkError:
    return LinkError(_missing(symbol), symbol, places, program, is_missing=True)


def _has_twice(symbol: str, places: tuple[Place, ...], program: str) -> LinkError:
    return LinkError(f"'{symbol}' is defined twice in this program", symbol, places, program)


def _missing(symbol: str) -> str:
    said = f"undefined reference to '{symbol}'"
    if symbol.startswith("vtable for "):
        return f"{said}: a virtual function of {symbol.removeprefix('vtable for ')} has no body, the first one that is neither inline nor pure"
    if symbol == "main":
        return f"{said}: no file of this program has a main function"
    if symbol in _LEFT_TO_THE_BOARD:
        return f"{said}: the C library leaves it to the board's code; --specs=nosys.specs, when linking, gives one that does nothing"
    return f"{said}: no file or library of this program defines it"


def last_name(symbol: str) -> str:
    """What the source calls it: twice for app::twice<int>(int), Shape for the vtable of app::Shape."""
    plain = re.sub(r"^(?:vtable|typeinfo|typeinfo name|VTT|non-virtual thunk) (?:for|to) ", "", symbol)
    plain = re.sub(r"\[abi:\w+\]", "", plain)
    while (shorter := re.sub(r"<[^<>]*>", "", plain)) != plain:
        plain = shorter
    names = re.findall(r"~?\w+", plain.partition("(")[0])
    return names[-1] if names else ""
