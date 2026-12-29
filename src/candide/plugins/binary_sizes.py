"""How large the functions of the built programs and shared libraries are, as `nm` tells, kept with the other facts:
the largest ones now, and what they were each time a program was read. Read when a chart or an agent asks."""

from __future__ import annotations

import collections
import pathlib
import re
import subprocess
import threading
from collections.abc import Iterable

from candide.core import programs
from candide.core.build_system import NO_BUILD, NO_BUILD_FOLDER, build_command, build_system
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range

SOURCE = "binary.sizes"
_KINDS = ("executable", "shared library", "shared module")
_SECONDS = 60.0  # for one program
_MOST_PROGRAMS = 50  # the largest files
_SHOWN, _KEPT = 500, 100  # functions of a program: now, and in the history
_LONGEST_NAME = 300
_NAMED = re.compile(r"(\d+) (\d+) (\S) (.+)", re.ASCII)
_FUNCTION = re.compile(r"(\d+) (\d+) [tTwWi] (.+)", re.ASCII)  # address, bytes, name
_TOP = Range(Position(0, 0), Position(0, 0))


def function_bytes(lines: Iterable[str]) -> dict[str, int]:
    """By name, the bytes of the functions `nm` lists. Two names of the same address (a constructor's) count once."""
    seen: set[str] = set()
    sizes: dict[str, int] = collections.Counter()
    for match in filter(None, map(_FUNCTION.fullmatch, lines)):
        if match[1] not in seen:
            seen.add(match[1])
            sizes[match[3][:_LONGEST_NAME]] += int(match[2])
    return dict(sizes)


def size_facts(program: str, stamp: list[int], sizes: dict[str, int]) -> list[Fact]:
    """The program with all its code, then its largest functions."""
    at = Location(program, _TOP)
    largest = sorted(sizes.items(), key=lambda each: (-each[1], each[0]))[:_SHOWN]
    return [
        Fact("binary", at, SOURCE, None, value=sum(sizes.values()), data={"stamp": stamp, "functions": len(sizes)}),
        *(Fact("binary_function", at, SOURCE, None, name, size) for name, size in largest),
    ]


class BinarySizes:
    """The reader `binaries` of the charts, and what agents ask of it."""

    def __init__(self, core):
        self._core = core
        self._reading = threading.Lock()
        core.fact_readers["binaries"] = self.read
        core.commands.command("facts.binary_sizes")(self.largest)

    def read(self) -> bool:
        """The programs built since they were read; they join the history together."""
        with self._reading:
            there = self._built()
            known = {fact.location.path: fact.data["stamp"] for fact in self._core.facts.all("binary")}
            self._core.facts.replace_files(SOURCE, {program: [] for program in known.keys() - there.keys()})
            new = {program: file for program, file in there.items() if known.get(program) != _stamp(file)}
            facts = {program: size_facts(program, _stamp(file), self._sizes(file)) for program, file in new.items()}
            self._core.facts.replace_files(SOURCE, facts)
            if facts:
                kept = [fact for each in facts.values() for fact in each[: _KEPT + 1]]
                self._core.facts.record(SOURCE, kept, commit=self._core.commit())
        return False

    def largest(self, limit: int = 20, program: str = "") -> dict:
        """The code of the programs and shared libraries of the active build folder, as last built: {programs [{program,
        bytes, change (since the time before), functions (how many)}], functions [{name, bytes, change, program}]}, the
        largest first, of one `program` when it is given. Build in release mode for sizes that mean something."""
        self.read()
        asked = {"program": program, "limit": max(limit, 1)}
        chosen = "where $program = '' or program = $program limit $limit"
        return {
            "programs": self._core.facts.query(f"select * from program_sizes {chosen}", asked),
            "functions": self._core.facts.query(f"select * from binary_functions {chosen}", asked),
        }

    def _built(self) -> dict[str, pathlib.Path]:
        """By the name shown, `builddir/app`; the largest files."""
        if build_system(self._core) is None:
            raise RuntimeError(NO_BUILD)
        model = self._core.commands.run(build_command(self._core, "model"))
        if model is None:
            raise RuntimeError(NO_BUILD_FOLDER)
        folder = model.folder.resolve()
        files = {
            file for target in model.targets if target.type in _KINDS and target.filenames
            if (file := (folder / target.filenames[0]).resolve()).is_relative_to(folder) and file.is_file()
        }
        largest = sorted(files, key=lambda file: (-file.stat().st_size, file))[:_MOST_PROGRAMS]
        return {f"{folder.name}/{file.relative_to(folder).as_posix()}": file for file in largest}

    def _sizes(self, file: pathlib.Path) -> dict[str, int]:
        return function_bytes(nm_lines(self._core.runner, self._core.workspace.root, file))


def nm_lines(runner, root: pathlib.Path, file: pathlib.Path, *, demangled: bool = True) -> list[str]:
    """The names in a program, each with its address and size in decimal. RuntimeError says why there are none."""
    nm = programs.find("nm", outside=[root]) or programs.find("llvm-nm", outside=[root])
    if nm is None:
        raise RuntimeError("nm is not installed: it comes with binutils or LLVM")
    argv = [nm, "--print-size", "--defined-only", *(["--demangle"] if demangled else []), "--radix=d", str(file)]
    lines: list[str] = []
    handle = runner.run(argv, root, lines.append)
    try:
        handle.wait(_SECONDS)
    except subprocess.TimeoutExpired:
        handle.cancel(0)
        raise RuntimeError(f"nm took more than {_SECONDS:g} s for {file.name}") from None
    return with_sizes(lines)


def with_sizes(lines: list[str]) -> list[str]:
    """A Mac's programs do not say how large a function is: each goes on to the next name of its kind then, and the last has none."""
    named = [match for match in map(_NAMED.fullmatch, lines) if match and not match[4].endswith("mh_execute_header")]
    if any(int(match[2]) for match in named):
        return lines
    ends: dict[int, tuple[int, str]] = {}  # by address, the next one, and its kind
    after = (0, "")
    for address, kind in sorted({int(match[1]): match[3].lower() for match in named}.items(), reverse=True):
        ends[address], after = after, (address, kind)
    sized = []
    for match in named:
        end, kind = ends[int(match[1])]
        sized.append(f"{match[1]} {end - int(match[1]) if kind == match[3].lower() else 0} {match[3]} {match[4]}")
    return sized


def _stamp(file: pathlib.Path) -> list[int]:
    status = file.stat()
    return [status.st_mtime_ns, status.st_size]
