"""What is wrong in VHDL and Verilog files, said as they are saved and in better words than the simulator's: slang reads Verilog, Verilator
adds what is allowed but seldom meant, GHDL reads VHDL. None of them runs the code."""

from __future__ import annotations

import re
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from candide.core import fpga_tools
from candide.core.facts import Fact
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE, resolve, shown
from candide.plugins.hdl_libraries import Libraries, without_consequences
from candide.plugins.hdl_messages import read_messages
from candide.plugins.hdl_project import VERILOG, VHDL, VHDL_RULES, in_language

SOURCE = "hdl"
_FOLDER = "candide-hdl-"  # where GHDL keeps what it read: none in the project for a file that is only saved
_MOST_SECONDS = 20
_TWICE = re.compile(r" was also defined in file ")


@dataclass(frozen=True)
class Group:
    """Files that are compiled together."""

    files: tuple[str, ...]
    designs: tuple[str, ...]  # those of them that are no test bench
    units: tuple[str, ...]  # what is made of them, when they are in VHDL
    libraries: Libraries = Libraries()


def slang(program: str, files: Iterable[str]) -> list[str]:
    # The chip's own blocks (a PLL) are in no file; a simulator says those that are missing.
    return [program, "--lint-only", "--ignore-unknown-modules", "--timescale", "1ns/1ps", "-Wextra", "--diag-source=false", *_included(files), *files]


def verilator(program: str, files: Iterable[str]) -> list[str]:
    return [program, "--lint-only", "-Wall", "-Wno-fatal", "-Wno-MODMISSING", "--timing", *_included(files), *files]


def _included(files: Iterable[str]) -> list[str]:
    return [f"-I{place}" for place in dict.fromkeys(path.rpartition("/")[0] or "." for path in files)]


class HdlCheck:
    """`groups`: what to compile together, now; `allowed`: whether the user trusts the folder."""

    def __init__(self, core, groups: Callable[[], list[Group]], allowed: Callable[[], bool]):
        self._core, self._root, self._groups, self._allowed = core, core.workspace.root, groups, allowed
        self._changed: set[str] = set()
        self._lock = threading.Lock()
        self._telling = threading.Lock()  # around what one of the build and the check says and forgets of the other
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-hdl")

    def stop(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)

    def all_of_it(self) -> None:
        """As the project opens, off the window's thread: it reads the files to know what goes together."""
        if self._allowed():
            self._worker.submit(lambda: self.changed([path for group in self._groups() for path in group.files]))

    def changed(self, paths: Iterable[str]) -> None:
        """Any thread. Several saves at once make one check."""
        with self._lock:
            waiting = bool(self._changed)
            self._changed.update(paths)
            if self._changed and not waiting:
                self._worker.submit(self._check)

    def _check(self) -> None:
        with self._lock:
            changed, self._changed = self._changed, set()
        if not self._allowed():
            return
        found: dict[str, list[Fact]] = {}
        said: dict[str, None] = {}  # once, though several groups have the file
        for group in self._groups():
            if not changed.isdisjoint(group.files) and (lines := self._said_of(group)) is not None:
                found |= {path: [] for path in group.files}
                said |= dict.fromkeys(lines)
        for fact in without_consequences(read_messages(said, self._root).facts):
            found.setdefault(fact.location.path, []).append(replace(fact, source=SOURCE))
        with self._telling:
            self._core.facts.replace_files(SOURCE, found)
            self._forget_the_builds(found)
        for language in (VERILOG, VHDL):
            if server := self._core.code_model.provider_of(language):
                server.say_again(found)

    def built(self, tell: Callable[[], None]) -> None:
        """`tell` gives what the build said: all that the check said is in it."""
        with self._telling:
            tell()
            self._core.facts.clear(SOURCE)

    def _forget_the_builds(self, paths: Iterable[str]) -> None:
        """What the last build said of these files was of their old text; what a simulation said as it ran stays until the next one."""
        facts = self._core.facts
        for path in paths:
            built = [fact for fact in facts.of(path, "diagnostic") if fact.source == BUILD_SOURCE]
            if len(kept := [fact for fact in built if fact.data.get("ran")]) != len(built):
                facts.replace(BUILD_SOURCE, path, kept)

    def _said_of(self, group: Group) -> list[str] | None:
        verilog, vhdl = in_language(group.files, VERILOG), in_language(group.files, VHDL)
        if verilog and vhdl:  # neither knows the modules of the other
            return self.verilog(verilog, in_language(group.designs, VERILOG))
        return self.vhdl(vhdl, group.units, group.libraries) if vhdl else self.verilog(verilog, group.designs)

    def verilog(self, files: Iterable[str], designs: Iterable[str]) -> list[str] | None:
        """Errors and warnings, a line each; None when nothing is there to find them. Warnings of Verilator are of the designs only: a
        test bench does what no chip could."""
        files, designs = list(files), list(designs)
        if (reader := fpga_tools.program("slang", self._root)) is None:
            return None
        lines = self._lines(slang(reader, files))
        if designs and not read_messages(lines, self._root).count("error") and (linter := fpga_tools.program("verilator", self._root)):
            lines += [line for line in self._lines(verilator(linter, designs)) if line.startswith("%Warning")]
        return lines

    def vhdl(self, files: list[str], units: Iterable[str], libraries: Libraries = Libraries()) -> list[str] | None:
        if (ghdl := fpga_tools.program("ghdl", self._root)) is None:
            return None
        with tempfile.TemporaryDirectory(prefix=_FOLDER, ignore_cleanup_errors=True) as folder:
            how = (*VHDL_RULES, f"--workdir={folder}")
            lines = self._imported(ghdl, how, files, libraries)
            for unit in units:
                lines += self._lines([ghdl, "-m", *how, *libraries.where(folder, unit), "-o", f"{folder}/{unit}", unit])
        if not units:  # several designs, which may each have a module of a same name
            lines = [line for line in lines if not _TWICE.search(line)]
        return list(dict.fromkeys(lines))

    def _imported(self, ghdl: str, how: tuple[str, ...], files: list[str], libraries: Libraries) -> list[str]:
        """GHDL learns nothing of the files it is given with one it cannot read: again without those."""
        lines: list[str] = []
        while files:
            said = [line for step in libraries.imports(ghdl, how, files) for line in self._lines(list(step))]
            lines += said
            wrong = {fact.location.path for fact in read_messages(said, self._root).facts if fact.data["severity"] == "error"}
            if not (left := [path for path in files if shown(resolve(path, self._root), self._root) not in wrong]) or len(left) == len(files):
                break
            files = left
        return lines

    def _lines(self, argv: list[str]) -> list[str]:
        lines: list[str] = []
        try:
            running = self._core.runner.run(argv, self._root, lines.append, fpga_tools.environment())
        except OSError:
            return []
        try:
            running.wait(_MOST_SECONDS)
        except subprocess.TimeoutExpired:
            running.cancel()
        return lines
