"""A compiler's assembly (GCC's or clang's, with -g1) read as functions: which instruction comes from which line of the
source, without what only the assembler needs. Pure."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import NamedTuple

from candide.core.files import unescaped
from candide.core.line_match import steps

Place = tuple[str, int]  # a file and a line, from 1
_HEAD = 3  # lines: a function that saves nothing starts, for clang, at its first statement, under its name

_COMMENT = ("#", "//", "@", ";", "/*")
_LABEL = re.compile(r'("[^"]*"|[\w.$@?]+):\s*(.*)')
_SETS = re.compile(r"[\w.$]+\s*=")
_FILE = re.compile(r'\.file\s+(\d+)\s+"((?:[^"\\]|\\.)*)"(?:\s+"((?:[^"\\]|\\.)*)")?')
_WORTH_CUTTING = 200  # functions
_LOC = re.compile(r"\.loc\s+(\d+)\s+(\d+)")
_DATA = re.compile(r"\.(long|quad|[hx]?word|byte|short|value|zero|string\d*|ascii|asciz|octa|single|double|float|skip|space|[1248]byte|[us]leb128)\b")
_ADDRESSES = re.compile(r"\.(long|quad|[hx]?word|byte|value|[1248]byte)\b")  # what a table of places to jump to is made of
_SECTION = re.compile(r"\.(section|text|data|bss|pushsection|popsection|previous)\b")
_MACH_O = re.compile(r"^\s*\.(build_version|subsections_via_symbols|macosx_version_min)\b", re.MULTILINE)
_WORD = re.compile(r"[\w.$]+")
_MANGLED = re.compile(r'\b_{1,3}Z[\w$]+(?:\.[\w$]+)*|"?\?[\w$@?]+"?')  # GCC's, and "?half@@YAMM@Z" as for Visual C++


class Row(NamedTuple):
    text: str
    place: Place | None  # the line it comes from
    is_label: bool = False


@dataclass
class Function:
    name: str
    start: Place | None = None  # the line that opens it
    rows: list[Row] = field(default_factory=list)
    tables: set[str] = field(default_factory=set)  # the names in its data: a `switch` jumps through a table of them

    @property
    def instructions(self) -> int:
        return sum(not row.is_label for row in self.rows)


@dataclass(frozen=True)
class Listing:
    """Functions as shown: a text, and for each of its lines the line of the source it comes from."""

    text: str = ""
    places: tuple[Place | None, ...] = ()
    instructions: int = 0
    left_out: int = 0  # lines past the most that were asked for
    notes: tuple[tuple[int, str], ...] = ()  # words after some of its lines, by row

    def rows_of(self, place: Place) -> list[int]:
        return [row for row, one in enumerate(self.places) if one == place]


def parse(text: str, folder: str, resolve: Callable[[str], str] = os.path.normpath) -> list[Function]:
    """The functions of an assembly file, in its order. `folder`: where the compiler ran, which its files' names start
    from; `resolve` gives each one name."""
    reader = _Reader(folder, resolve, mach_o=_MACH_O.search(text) is not None)
    for line in text.splitlines():
        reader.read(line.strip())
    return [_without_unused_labels(function) for function in reader.functions if function.instructions]


def about(text: str, name: str) -> str:
    """The functions of an assembly file that have lines of a source file called `name` (its last part): of a file full of templates, a
    hundredth of it. A clang's table of places to jump to comes after its function: what follows one is kept too."""
    files = list(_FILE.finditer(text))
    numbers = {file[1] for file in files if unescaped(file[3] or file[2]).replace("\\", "/").rpartition("/")[2] == name}
    parts = text.split("\t.cfi_endproc\n")
    if not numbers or len(parts) < _WORTH_CUTTING:
        return text
    of_it = re.compile(rf"\.loc\s+(?:{'|'.join(numbers)})\s")
    kept = [of_it.search(part) is not None for part in parts]
    chosen = [part for at, part in enumerate(parts) if kept[at] or at and kept[at - 1]]
    whose = _MACH_O.search(parts[0])  # which assembler it is for
    return "\n".join([whose[0] if whose else "", *(file[0] for file in files), *chosen])


class _Reader:
    def __init__(self, folder: str, resolve: Callable[[str], str], mach_o: bool):
        self._folder, self._resolve, self._mach_o = folder, resolve, mach_o
        self._files: dict[str, str] = {}
        self._place: Place | None = None
        self._in_debug = False  # a section that tells of the code, not one of it
        self.functions: list[Function] = []

    def read(self, line: str) -> None:
        if not line or line.startswith(_COMMENT) or _SETS.match(line):
            return
        if label := _LABEL.match(line):
            self._label(label[1].strip('"'))
            self.read(label[2])
        elif line.startswith("."):
            self._directive(line)
        elif self.functions:
            self.functions[-1].rows.append(Row(line, self._place))

    def _label(self, name: str) -> None:
        if not self._is_local(name):
            self.functions.append(Function(name))
            self._place = None
        elif self.functions:
            self.functions[-1].rows.append(Row(name, None, is_label=True))

    def _is_local(self, name: str) -> bool:
        return name.startswith(".") or name.isdigit() or (self._mach_o and name.startswith(("L", "l")))

    def _directive(self, line: str) -> None:
        if loc := _LOC.match(line):
            self._at(self._files.get(loc[1]), int(loc[2]))
        elif file := _FILE.match(line):
            parts = [unescaped(part) for part in file.groups()[1:] if part is not None]
            self._files[file[1]] = self._resolve(os.path.join(self._folder, *parts))
        elif _SECTION.match(line):
            self._in_debug = "debug" in line or "__DWARF" in line
        elif _DATA.match(line) and self.functions:
            self._data(self.functions[-1], line)

    def _data(self, function: Function, line: str) -> None:
        """The label above it is the data's, not a place jumped to."""
        while function.rows and function.rows[-1].is_label:
            function.rows.pop()
        if not self._in_debug and _ADDRESSES.match(line):
            function.tables.update(_WORD.findall(line))

    def _at(self, file: str | None, line: int) -> None:
        self._place = (file, line) if file and line else None  # line 0: the compiler's own
        if self._place and self.functions and self.functions[-1].start is None:
            self.functions[-1].start = self._place


def _without_unused_labels(function: Function) -> Function:
    used = {word for row in function.rows if not row.is_label for word in _WORD.findall(row.text)}
    used |= {word[:-1] for word in used if word[:-1].isdigit() and word[-1] in "bf"}  # `1b`: the label 1 before
    used |= function.tables
    return replace(function, rows=[row for row in function.rows if not row.is_label or row.text in used])


def starting_in(functions: Iterable[Function], file: str, first: int, last: int) -> list[Function]:
    """The functions of these lines: of a template, each of the kinds it was made for."""
    return [one for one in functions if one.start is not None and one.start[0] == file and first <= one.start[1] <= last]


def holding(functions: Iterable[Function], file: str, first: int, last: int) -> list[Function]:
    """The functions with an instruction that comes from these lines, theirs or another's put in line there."""
    return [
        one for one in functions
        if any(row.place is not None and row.place[0] == file and first <= row.place[1] <= last for row in one.rows)
    ]


def lines_around(functions: Iterable[Function], file: str, line: int) -> tuple[int, int] | None:
    """The lines of the function `line` is in, for want of a language server. None: of none that has its own assembly.
    simplify: its last line is the last that gave an instruction, before the next function starts."""
    functions = list(functions)
    here = [one for one in functions if one.start is not None and one.start[0] == file]
    starts = sorted({one.start[1] for one in here})
    first = max((start for start in starts if start <= line), default=None)
    after = min((start for start in starts if start > line), default=None)
    if first is not None and line <= (last := _last_line(here, first, after)):
        return first, last
    if after is not None and after - line <= _HEAD and not holding(functions, file, line, line):
        return line, _last_line(here, after, min((start for start in starts if start > after), default=None))
    return None


def _last_line(functions: Iterable[Function], start: int, before: int | None) -> int:
    lines = [row.place[1] for one in functions if one.start[1] == start for row in one.rows if row.place and row.place[0] == one.start[0]]
    return max((line for line in lines if before is None or line < before), default=start)


def mangled(functions: Iterable[Function]) -> list[str]:
    """The names in them that a program can make readable: c++filt, or llvm-undname for those that start with a `?`."""
    texts = (text for one in functions for text in (one.name, *(row.text for row in one.rows)))
    return sorted({name.strip('"') for text in texts for name in _MANGLED.findall(text)})


def readable(text: str, names: Mapping[str, str]) -> str:
    return _MANGLED.sub(lambda found: names.get(found[0].strip('"'), found[0]), text)


def undecorated(said: str) -> dict[str, str]:
    """What llvm-undname answers: each name, what it means on the next line, an empty one."""
    parts = (part.splitlines() for part in said.split("\n\n"))
    return {lines[0]: lines[1] for lines in parts if len(lines) == 2}


def listing(functions: Iterable[Function], names: Mapping[str, str], most: int, notes: Mapping[tuple[int, int], str] = MappingProxyType({})) -> Listing:
    """At most `most` lines of them. `notes`: what to say after a function's row, by the number of both."""
    functions = list(functions)
    lines: list[tuple[str, Place | None]] = []
    said: list[tuple[int, str]] = []
    for number, one in enumerate(functions):
        lines += [("", None)] if lines else []
        lines.append((f"{readable(one.name, names)}:", one.start))
        said += [(len(lines) + row, notes[number, row]) for row in range(len(one.rows)) if (number, row) in notes]
        lines += [(_shown(row, names), row.place) for row in one.rows]
    kept = lines[:most]
    return Listing(
        "\n".join(text for text, _place in kept), tuple(place for _text, place in kept),
        sum(one.instructions for one in functions), len(lines) - len(kept), tuple(note for note in said if note[0] < len(kept)),
    )


def _shown(row: Row, names: Mapping[str, str]) -> str:
    if row.is_label:
        return f"{row.text}:"
    what, _, operands = row.text.partition("\t")
    return f"    {what:<7} {readable(operands, names).expandtabs(1)}".rstrip()


def differences(one: Listing, other: Listing) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]]]:
    """The lines of each that the other does not have, as a document's `set_line_changes` takes them. A label's number
    is no difference."""
    changes = [each for each in steps(_comparable(one.text), _comparable(other.text)) if each[0] != "equal"]
    left = [(a, b - a, "modified" if d > c else "added") for _tag, a, b, c, d in changes if b > a]
    right = [(c, d - c, "modified" if b > a else "added") for _tag, a, b, c, d in changes if d > c]
    return left, right


def _comparable(text: str) -> list[str]:
    return [" ".join(re.sub(r"\.?\bL\w*\d+\b", "L", line).split()) for line in text.split("\n")]


def _alike(one: list[str], other: list[str]) -> int:
    """How many lines they begin with alike."""
    return next((at for at, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))


def moved(lines: tuple[int, int], before: str, after: str) -> tuple[int, int]:
    """Where the lines `lines` of the text `before`, from 1, are in the text `after`: an edit within them is theirs."""
    old, new = before.split("\n"), after.split("\n")
    head = _alike(old, new)
    tail = _alike(old[head:][::-1], new[head:][::-1])
    changed_until, longer = len(old) - tail, len(new) - len(old)  # the lines old[head:changed_until] changed
    first, last = lines
    if head >= last:
        return lines
    if changed_until < first:
        return first + longer, last + longer
    first = min(first, head + 1)
    return first, max(first, last + longer)
