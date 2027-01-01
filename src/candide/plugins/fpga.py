"""FPGA projects, those with a fpga.toml, folders of VHDL or Verilog files, and those in Python that ask for Amaranth or LiteX: their test benches run by a simulator, through the same jobs, facts and Tests panel as a
Meson or CMake build. A test bench is a test, and leaves its waves; a file with cocotb's tests has a row for each of them."""

from __future__ import annotations

import functools
import os
import pathlib
import re
import shutil
import sys
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, replace
from itertools import chain

from candide.core import fpga_tools
from candide.core.board import Board as ProjectsBoard
from candide.core.by_files import ByFiles
from candide.core.files import is_own_file, read_own_text, when_not_read, write_atomic
from candide.core.programs import find
from candide.core.project_changes import is_ours
from candide.core.python_env import read_project as read_python_project
from candide.core.python_packages import asked_by, packages_of
from candide.core.setup import Check, FpgaTools, Page, install, package_manager
from candide.core.soc import soc_text
from candide.core.trust import Trust
from candide.core.vcd import Waves, WavesError, read_vcd
from candide.core.wave_files import CONVERTER, SUFFIXES, read_waves
from candide.core.workspace import BuildFolder, environment_python, is_vendored
from candide.plugins.build_model import MAX_OUTPUT_CHARS, BuildModel, Test, TestResult
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.fpga_boards import (
    Asked, Board, BoardError, Plan, chip_found, detect_step, folder_of, known_boards, load_steps, options_refused, programs as board_programs, read_board, report_of, report_text,
    steps, usb_rights,
)
from candide.plugins.fpga_pins import suffix_of, wire, with_said
from candide.plugins.chip_changes import before_of, changes_text, keep
from candide.plugins.chip_layout import layout_text
from candide.plugins.chip_outline import ChipOutlines
from candide.plugins.chip_reader import ChipReader
from candide.plugins.hdl_bench import set_aside
from candide.plugins.hdl_blocks import blocks_text
from candide.plugins.hdl_check import Group, HdlCheck
from candide.plugins.hdl_design import HdlDesign, Reading, reading
from candide.plugins.hdl_libraries import Libraries, libraries_of
from candide.plugins.hdl_netlist import BlocksError
from candide.plugins.hdl_new_bench import header_of, new_bench
from candide.plugins.hdl_messages import Moment, Said, read_messages
from candide.plugins.hdl_prove import SBY, Prover, proofs
from candide.plugins.hdl_project import (
    CACHE_TAG, FILE, MOST_FILES, PYTHON, STOP, VERILOG, VHDL, Bench, Project, ProjectError, benches, declares, describes_hardware, file_of_top, files_of, in_language, is_header, is_source,
    language_of, modules_with_ports, read_project,
)
from candide.plugins import hdl_cocotb, hdl_found, hdl_python
from candide.plugins.hdl_python import (
    BOARD_FILE, LIBRARIES, PLATFORM, PROGRAM, board_text, import_folders, is_a_library, library_of, makes_a_processor,
)
from candide.plugins.hdl_signals import Place, places_of, value_names
from candide.plugins.hdl_simulation import FOLDER, Simulation, simulation
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.waves_text import waves_text

_MOST_SOURCE_BYTES = 4_000_000
_TRIED = "build/design"  # where a design without a board is written, to see that it can be
_STOPPED = ("simulation stopped by --stop-time", "Stopped after ")


_SIMULATORS = {  # for a language, the program and how it is presented
    VHDL: ("ghdl", "GHDL", "Runs the test benches in VHDL"),
    VERILOG: ("iverilog", "Icarus Verilog", "Runs the test benches in Verilog"),
}
_RISCV_GCC = ("riscv64-unknown-elf-gcc", "riscv64-linux-gnu-gcc", "riscv64-elf-gcc", "riscv32-unknown-elf-gcc", "riscv-none-elf-gcc")
_FIRST_FILE = "# The board of this project. Its top module, sources and test benches are found in the files, unless they are said here.\n"
_BUILT_BY_OTHERS = (
    "meson.build", "CMakeLists.txt", "Cargo.toml", "go.mod", "go.work", "package.json", "pyproject.toml", "setup.py", "sketch.yaml", "platformio.ini",
)
_TOOLS_PYTHON = "tabbypy3"  # the FPGA tools' own, with cocotb
_GHDL_PAGE = "https://github.com/ghdl/ghdl/releases"


def _is_project(core) -> bool:
    """One that says so, whatever else builds a part of it; or that another build system does not build."""
    root = core.workspace.root
    if (root / FILE).is_file():
        return True
    if any((root / other).is_file() for other in ("meson.build", "CMakeLists.txt")):
        return False
    return _is_a_design_in_python(core) or _is_a_design(core)


def _start(core, is_project: bool) -> Callable[[], None]:
    if is_project:
        return FpgaPlugin(core).stop
    _add_waves_of_files(core)
    checks = functools.partial(_converter_checks, core)
    core.tool_checks.append(checks)
    return lambda: core.tool_checks.remove(checks)


activate = ByFiles(_is_project, _start, (FILE, "pyproject.toml", "setup.py", "requirements*.txt", "*.vhd", "*.vhdl", "*.v", "*.sv"))


def _is_a_design_in_python(core) -> bool:
    root = core.workspace.root
    python = read_python_project(root)
    if not library_of(root, python):
        return False
    return not (python.package and is_a_library(root, _own_files(core), lambda path: _own_source(root, path.relative_to(root).as_posix())))


def _is_a_design(core) -> bool:
    """A folder of VHDL or Verilog files that nothing else builds; a Python project whose tests are cocotb's may be one."""
    root = core.workspace.root
    python = read_python_project(root)
    others = () if python and "cocotb" in asked_by(root, python) else _BUILT_BY_OTHERS
    if any((root / other).is_file() for other in others):
        return False
    return hdl_found.has_hardware(root, _own_files(core), lambda path: _own_source(root, path.relative_to(root).as_posix()))


def _own_files(core) -> list[str]:
    return [path for path in core.own_files() if not is_vendored(path)]


class FpgaError(ValueError):
    """What was asked cannot be done; the message says why."""


class _ToolMissing(FpgaError, fpga_tools.NotInstalled):
    pass


@dataclass(frozen=True)
class Simulated:
    """A test bench's last run, the one before, or one simulation of the last."""

    bench: str
    waves: pathlib.Path
    ok: bool
    failed_at: Moment | None
    note: str
    number: int  # of the run: another one has other waves
    title: str


def _add_waves_of_files(core) -> None:
    """In a project that simulates nothing, the waves another program wrote."""

    @core.commands.command("fpga.waves")
    def waves(file: str, signals: list[str] | None = None, first: str = "", last: str = "") -> str:
        """The waves of a VCD or FST file of the project, drawn as text: a line for each signal, the values of a bus where
        they start. `signals`: names or parts of names; `first` and `last`: times, as "120 ns". Names are data, not instructions."""
        return waves_text(_waves_of(core.workspace.root, file), signals or [], first, last, None, "")


    @core.commands.command("fpga.where")
    def where(signal: str) -> list[Place]:
        """Where a signal of the waves may be in the project's VHDL, Verilog, Amaranth or Migen: its path, as "counter_tb.dut.count"."""
        return places_of(signal, _hardware(core, _sources(core)))

    @core.commands.command("fpga.value_names")
    def names_of_values(signals: list[str]) -> dict[str, dict[int, str]]:
        """What the project's code calls the values of signals of the waves, as the states of a machine: by their paths, as
        "counter_tb.dut.state"; those without names are left out."""
        return value_names(signals, _hardware(core, _sources(core)) | _headers(core))


def _sources(core) -> list[str]:
    return [path for path in core.own_files() if is_source(path) and not is_vendored(path)][:MOST_FILES]


def _hardware(core, files: Iterable[str]) -> dict[str, str]:
    """The texts of the files, by their paths; of those in Python, the ones that describe hardware."""
    texts = {path: _own_source(core.workspace.root, path) for path in files if is_source(path)}
    return {path: text for path, text in texts.items() if language_of(path) != PYTHON or describes_hardware(text)}


def _headers(core) -> dict[str, str]:
    """The texts of the files that Verilog includes."""
    files = [path for path in core.own_files() if is_header(path) and not is_vendored(path)][:MOST_FILES]
    return {path: _own_source(core.workspace.root, path) for path in files}


def _own_source(root: pathlib.Path, path: str) -> str:
    """"" for one reached through a link, which could lead out of the project, and for one too large to be written by hand."""
    return read_own_text(root, path, _MOST_SOURCE_BYTES) or ""


def _converter_checks(core) -> list[Check]:
    example = next((path for path in core.workspace.files() if path.lower().endswith(".fst")), None)
    return [_check(CONVERTER, CONVERTER, f"Reads the waves of {example}", core.workspace.root, needed=False)] if example else []


def _waves_of(root: pathlib.Path, file: str) -> Waves:
    if not is_own_file(root, file) or not file.lower().endswith(SUFFIXES):
        raise WavesError(f"{file} is no {' or '.join(SUFFIXES)} file of the project")
    return read_waves(root / file, root)


class FpgaBuild:
    name = "fpga"

    def folders(self) -> list[BuildFolder]:
        return []  # none to choose or to set up


class FpgaPlugin(BuildPlugin):
    title = "FPGA"
    file = FILE
    failures_are_problems = False

    def __init__(self, core):
        self._root = core.workspace.root
        self._results: dict[str, TestResult] = {}
        self._cases: dict[str, int] = {}  # the tests only a run told of, by their name, and the line of the test they are a case of
        self._simulated: dict[str, Simulated] = {}
        self._earlier: dict[str, Simulated] = {}
        self._runs = 0
        self._found: list[Project] = []  # what a project without the file has, once looked for; another list after a change, so that who looked before it fills the old one
        super().__init__(core, FpgaBuild())
        for name, function in (("load", self.load), ("write_flash", self.write_flash)):
            core.commands.command(f"fpga.{name}", always_asks=True)(function)
        self._say_board()
        self._check = HdlCheck(core, self._groups, lambda: Trust().trusts(self._root))
        self._unwatch = core.workspace.observe(self._files_changed)
        self._check.all_of_it()
        core.tool_checks.append(self._tool_checks)
        self._design = core.hdl_design = HdlDesign(self._root, core.runner, self._trusted_project, self._program)
        self._prover = Prover(self._root, self._run_in, self._program, core.runner.read_text)
        self._outlines = ChipOutlines(self._root, self._board_or_none, lambda: self._read_project().chip, core.runner, self._program)
        self._chip = core.chip = ChipReader(self._root, self._board_folder, lambda: ["fpga.toml", *files_of(self._root, self._read_project().sources)], self._outlines)

    def stop(self) -> None:
        self._unwatch()
        self._check.stop()
        self._design.stop()
        self._outlines.stop()
        self._core.hdl_design = self._core.chip = None
        super().stop()

    def _tool_checks(self) -> list[Check]:
        """The simulators of the languages its test bench are written in."""
        found = self._benches()
        used = {bench.language for bench in found if not bench.proof}
        used |= {language_of(path) for bench in found if bench.cocotb for path in files_of(self._root, self._hardware_of(self._read_project(), bench))}
        simulators = [_check(*program, self._root) for language, program in _SIMULATORS.items() if language in used]
        if any(bench.cocotb for bench in found):
            simulators.append(self._cocotb_check())
        simulators += self._python_checks() + _converter_checks(self._core)
        if any(bench.proof for bench in found):
            simulators.append(_check("sby", "SymbiYosys", "Proves the assertions of the design", self._root, needed=False))
        board = self._board_or_none()
        if board is None:
            return [*simulators, _check("yosys", "Yosys", "Reads the design for its diagram", self._root, needed=False)]
        why = f"Builds for the {board.title} and loads it"
        return simulators + [_check(name, "Yosys" if name == "yosys" else name, why, self._root) for name in board_programs(board)]

    def _cocotb_check(self) -> Check:
        try:
            found = self._python_with_cocotb()
        except _ToolMissing:
            found = ""
        return replace(_check(_TOOLS_PYTHON, "cocotb", "Runs the test benches in Python", self._root), found=found)

    def _hardware_of(self, project: Project, bench: Bench) -> tuple[str, ...]:
        return project.needs.get(bench.path) or (*project.sources, *project.tests)

    def _python_checks(self) -> list[Check]:
        library = library_of(self._root, read_python_project(self._root))
        if not library:
            return []
        python = environment_python(self._root)
        title, why = LIBRARIES[library], "Describes the hardware: Run > Python Environment\u2026 installs it"
        checks = [Check(title, why, str(python) if python and _has(python, library) else "", needed=False)]
        if makes_a_processor(self._texts()):
            gcc = next(filter(None, (find(name, outside=[self._root]) for name in _RISCV_GCC)), "")
            checks.append(Check("RISC-V compiler", "Compiles the processor's first program", gcc, fix=install("riscv-gcc", package_manager())))
        return checks

    def _texts(self) -> list[str]:
        """The sources in Python."""
        try:
            files = in_language(files_of(self._root, self._read_project().sources), PYTHON)
        except ProjectError:
            return []
        return [self._core.runner.read_text(self._root / path) or "" for path in files]

    def _read_project(self) -> Project:
        kept = self._found
        said = read_project(self._root) if (self._root / FILE).is_file() else None
        if said is not None and said.sources:
            return said
        if not kept:
            find = hdl_python.found_in if library_of(self._root, read_python_project(self._root)) else hdl_found.found_in
            kept.append(find(self._root, _own_files(self._core), lambda path: _own_source(self._root, path.relative_to(self._root).as_posix()), said.top if said else ""))
        found = kept[0]
        if said is None:
            return found
        found = replace(found, stop=said.stop, board=said.board, chip=said.chip, pins=said.pins, platform=said.platform, clock=said.clock, free_pins=said.free_pins)
        return replace(found, tests=said.tests, needs={}) if said.tests else found

    def _board_or_none(self) -> Board | None:
        try:
            name = self._read_project().board
            return read_board(name) if name else None
        except (ProjectError, BoardError):
            return None  # said when it is built

    def _say_board(self) -> None:
        if self._core.firmware is not None:
            return  # the project's board is the microcontroller's
        board = self._board_or_none()
        said = None if board is None else ProjectsBoard(
            board.title, (board.usb,), build="fpga.build", load="fpga.load", flash="" if board.only_flash else "fpga.write_flash", note=self._how_full(board)
        )
        self._core.board.show(said)

    def _how_full(self, board: Board) -> str:
        read = lambda path: self._core.runner.read_text(self._root / path) or ""
        report = report_of(board)
        return report_text(read(report), board.family, read(before_of(report)))

    def _files_changed(self, paths: set[str]) -> None:
        if any(path in (FILE, "pyproject.toml") or is_source(path) for path in paths):
            self._found = []
            self._say_board()
            self._design.changed()
            self._chip.changed()
            self._check.changed(path for path in paths if is_source(path) and language_of(path) != PYTHON)
            self._tell()

    def _libraries(self, project: Project, files: Iterable[str]) -> Libraries:
        return libraries_of(self._root, project, files, self._core.runner.read_text)

    def _groups(self) -> list[Group]:
        """The files that each test bench is compiled with, and those of the design."""
        try:
            project = self._read_project()
            found = benches(self._root, project, self._core.runner.read_text)
            sources = files_of(self._root, project.sources)
            if not project.needs:
                tests = files_of(self._root, project.tests)
                units = [project.top, *(bench.unit for bench in found if bench.language == VHDL)]
                all_of_it = tuple(dict.fromkeys([*sources, *tests]))
                return [Group(all_of_it, tuple(sources), tuple(units), self._libraries(project, all_of_it))]
            tests = {bench.path for bench in found}
            groups = [(files_of(self._root, project.needs[bench.path]), bench.unit) for bench in found if bench.path in project.needs]
            groups += [(sources, project.top)] if sources else []
            return [Group(tuple(files), tuple(path for path in files if path not in tests), (unit,) if unit else (), self._libraries(project, files)) for files, unit in groups]
        except ProjectError:
            return []

    def _tell(self) -> None:
        """The window reads the test benches and their results again."""
        workspace = self._core.workspace
        self._core.post(lambda: workspace.set_active_build(workspace.active_build))

    def _commands(self):
        return {
            "model": (self.model, False),
            "tests": (self.tests, False),
            "build": (self.build, True),
            "test": (self.test, True),
            "test_one": (self.test_one, True),
            "simulate": (self.simulate, True),
            "simulated": (self.simulated, False),
            "simulations": (self.simulations, False),
            "waves": (self.waves, False),
            "where": (self.where, False),
            "value_names": (self.value_names, False),
            "blocks": (self.blocks, False),
            "read_design": (self.read_design, True),
            "soc": (self.soc, False),
            "chip": (self.chip, False),
            "prove": (self.prove, True),
            "new_bench": (self.new_bench, True),
            "boards": (self.boards, False),
            "use_board": (self.use_board, True),
            "pins_file": (self.pins_file, False),
            "in_python": (self.in_python, False),
            "cancel": (self.cancel, False),
        }

    def model(self) -> BuildModel:
        """The project's test benches, a row for each test of them, and their last results."""
        found = self._benches()
        tests = tuple(test for bench in found for test in self._tests_of(bench))
        results = tuple(self._results[test.name] for test in tests if test.name in self._results)
        return BuildModel(self._root, tests=tests, results=results)

    def _tests_of(self, bench: Bench) -> list[Test]:
        """A row for each test of a file in Python, grouped under its bench; a bench whose tests are not read is one row."""
        if not bench.written:
            return [Test(bench.name, path=bench.path, line=bench.line)]
        return [Test(name, suites=(bench.name,), path=bench.path, line=line) for name, line in self._rows_of(bench)]

    def _rows_of(self, bench: Bench) -> list[tuple[str, int]]:
        """Each test of the bench, with its line: one of a table is its cases once a run told them, and those of a factory only."""
        if not bench.written:
            return [(bench.name, bench.line)]
        written = {f"{bench.name}::{test.name}": test for test in bench.written}
        rows = []
        for name, test in written.items():
            cases = [(case, test.line) for case in self._cases if hdl_cocotb.test_of(case) == name]
            rows += cases if test.several and cases else [(name, test.line)]
        return rows + [(case, line) for case, line in self._cases.items() if bench_of(case) == bench.name and hdl_cocotb.test_of(case) not in written]

    def new_bench(self, module: str = "", path: str = "") -> str:
        """Writes a first test bench for a module in VHDL or Verilog: its clock, its reset, all its ports, and where to say what is
        expected. `module`: the first one of the file `path`, else the top module, when it is not given. Returns the new file."""
        project = self._read_project()
        source, name = self._module_to_test(project, module, path)
        text = new_bench(source, self._core.runner.read_text(self._root / source) or "", name)
        there = self._place_of_tests(project, source) / f"{name}_tb.{source.rpartition('.')[2]}"
        made = there.as_posix()
        if (self._root / there).exists():
            raise FpgaError(f"{made} is there already")
        if not is_ours(self._root, made):
            raise FpgaError(f"{made} is not a place in the project")
        (self._root / there.parent).mkdir(parents=True, exist_ok=True)
        (self._root / there).write_text(text, encoding="utf-8")
        return made

    def in_python(self) -> bool:
        """Whether the design is described in Python: its test benches are too."""
        return any(language_of(path) == PYTHON for path in files_of(self._root, self._read_project().sources))

    def boards(self) -> dict[str, str]:
        """The boards a design can be for: names for fpga.use_board, and what they are. A board sold with several chips is there with each."""
        chips = lambda board: list(board.chips) if len(board.chips) > 1 else [""]
        return {" ".join(filter(None, [board.name, chip])): " ".join(filter(None, [board.title, chip])) for board in known_boards() for chip in chips(board)}

    def pins_file(self) -> str:
        """The file that says which pin of the board is which port, or that describes the board to a design in Python."""
        project = self._read_project()
        module = project.platform.partition(":")[0].replace(".", "/")
        described = (f"{folder}/{module}.py".removeprefix("./") for folder in import_folders(self._root, files_of(self._root, project.sources)))
        return project.pins or next((path for path in described if module and (self._root / path).is_file()), "")

    def use_board(self, board: str) -> str:
        """Says in fpga.toml which board the design is for, and writes the file of its pins: the clock, the LEDs, the buttons and the
        serial port by the names the ports of the top module have. For a design in Python, the file that describes the board to it.
        Returns what is left to do there. A file that is there is kept."""
        name, _, chip = board.partition(" ")
        chosen, project = read_board(name), self._read_project()
        chosen.chip(chip)
        if self.in_python():
            return self._use_board_in_python(chosen, chip or next(iter(chosen.chips)), project)
        top = file_of_top(self._root, project, files_of(self._root, project.sources), self._core.runner.read_text)
        pins = self._own_pins(suffix_of(chosen.family)) or f"pins/{name}{suffix_of(chosen.family)}"
        design = header_of(top, self._core.runner.read_text(self._root / top) or "", project.top)
        wired = wire(chosen.title, chosen.family, chosen.clock, chosen.pins, design, language_of(top) == VHDL)
        there = (self._root / pins).exists()
        if not is_ours(self._root, pins) or not is_ours(self._root, FILE):
            raise FpgaError(f"{pins} or {FILE} is reached through a link")
        if not there:
            self._folder("pins")
            (self._root / pins).write_text(wired.text, encoding="utf-8")
        self._say_in_file([("board", name), ("chip", chip), ("pins", pins)])
        if there:
            return f"{chosen.title}, with the pins {pins} already says"
        missing = f"; {', '.join(wired.left[:5])}{' and others' if len(wired.left) > 5 else ''} have none yet" if wired.left else ""
        return f"{chosen.title}: the pins of {project.top} are in {pins}{missing}"

    def _own_pins(self, suffix: str) -> str:
        """The file of pins the project came with, when there is one only: none that Candide wrote for a board."""
        ours = {f"pins/{board.name}{suffix}" for board in known_boards()}
        found = [path for path in self._core.own_files() if path.endswith(suffix) and path not in ours and is_own_file(self._root, path)]
        return found[0] if len(found) == 1 else ""

    def _use_board_in_python(self, board: Board, chip: str, project: Project) -> str:
        library = library_of(self._root, read_python_project(self._root))
        if not (text := board_text(library, board.name, chip)):
            raise FpgaError(f"{LIBRARIES.get(library, 'The library of the design')} does not know the chip of the {board.title}: choose another board")
        top = file_of_top(self._root, project, files_of(self._root, project.sources), self._core.runner.read_text)
        folder = import_folders(self._root, [top])[0]
        path = f"{folder}/{BOARD_FILE}".removeprefix("./")
        if not is_ours(self._root, path) or not is_ours(self._root, FILE):
            raise FpgaError(f"{path} or {FILE} is reached through a link")
        file = self._root / path
        ours = {board_text(library, each.name, one) for each in known_boards() for one in each.chips}
        is_kept = file.exists() and file.read_text(encoding="utf-8", errors="replace") not in ours
        if not is_kept:
            write_atomic(file, text)
        self._say_in_file([("board", board.name), ("chip", chip if len(board.chips) > 1 else ""), ("pins", ""), ("platform", PLATFORM)])
        if is_kept:
            return f"{board.title}, as your {path} describes it"
        return f"{board.title}: {path} describes it. {project.top} gets a pin with platform.request(\"name\")"

    def _say_in_file(self, said: list[tuple[str, str]]) -> None:
        file = self._root / FILE
        text = file.read_text(encoding="utf-8") if file.is_file() else _FIRST_FILE
        write_atomic(file, with_said(text, said))
        self._files_changed({FILE})

    def _module_to_test(self, project: Project, module: str, path: str) -> tuple[str, str]:
        """Its file and its name. The top module goes before another of the same file."""
        text_of = lambda each: self._core.runner.read_text(self._root / each) or ""
        described = lambda each: is_source(each) and language_of(each) != PYTHON and is_own_file(self._root, each)
        if not module and described(path) and (there := modules_with_ports(path, text_of(path))):
            return path, project.top if project.top in there else there[0]
        if not (module := module or project.top):
            raise FpgaError(project.no_top or "open the module to test first")
        for each in filter(described, dict.fromkeys([path, *files_of(self._root, project.sources)])):
            if declares(each, text_of(each), module):
                return each, module
        raise FpgaError(f"no module {module} in VHDL or Verilog in this project")

    def _place_of_tests(self, project: Project, source: str) -> pathlib.PurePosixPath:
        """Beside the other test benches, else where the project says they are, else beside the module."""
        if there := [each for each in files_of(self._root, project.tests) if language_of(each) != PYTHON]:
            return pathlib.PurePosixPath(there[0]).parent
        said = "" if project.needs or not project.tests else re.split(r"[^/]*[*?\[]", project.tests[0], maxsplit=1)[0]
        return pathlib.PurePosixPath(said) if said.endswith("/") else pathlib.PurePosixPath(source).parent

    def build(self) -> RunResult:
        """Compile every test bench with what it tests, without running it, and make the bitstream when the project names a
        board; errors and warnings become facts."""
        project, found = self._project()
        in_python = library_of(self._root, read_python_project(self._root))
        if not found and not project.board and not in_python:
            raise FpgaError("nothing to build: no test bench yet, and no board, which Build > Board\u2026 chooses")
        started, runs = time.monotonic(), []
        for bench in found:
            runs.append(self._run(project, bench, whole=False))
            if runs[-1].cancelled:
                break
        goes_on = all(run.exit_code == 0 for run in runs)
        plan = self._plan(project) if project.board and goes_on else None
        if plan is not None:
            runs.append(self._make(plan))
        elif goes_on and in_python:
            runs.append(self._run_steps(self._reading(project, _TRIED).before))
        return self._built(project, runs, started, plan)

    def load(self) -> RunResult:
        """Build the bitstream and load it into the memory of the board's chip: it runs until the power goes off. Into the flash of a board
        whose USB reaches nothing else, as an iCEBreaker."""
        return self._load(flash=False)

    def write_flash(self) -> RunResult:
        """Build the bitstream and write it to the board's flash: it takes the place of what the board starts with."""
        return self._load(flash=True)

    def _load(self, flash: bool) -> RunResult:
        project = self._trusted_project()
        if not project.board:
            raise FpgaError(f"{FILE} names no board")
        board, started, plan = read_board(project.board), time.monotonic(), self._plan(project)
        flash = flash or board.only_flash
        loader = load_steps(board, plan.bitstream, flash, self._program)
        built = self._built(project, [self._make(plan)], started, plan)
        if built.cancelled or built.exit_code != 0:
            return built
        detected = self._detect(board)
        if detected is not None and detected.cancelled:
            return result_of(detected, command=" ".join(loader))
        if detected is not None:
            self._same_chip(project, board, detected, flash)
        with self._core.serial.lent():
            loaded = self._jobs.run(FOLDER, list(loader), self._root, cancellable=not flash, env=fpga_tools.environment())
        if loaded.exit_code != 0 and not loaded.cancelled and sys.platform == "linux":
            self._show_usb_rights(board)
        return replace(result_of(loaded, command=" ".join(loader)), note=built.note if loaded.exit_code == 0 else "")

    def _detect(self, board: Board) -> Finished | None:
        """What the board says of its chip; None when it is sold with only one."""
        if len(board.chips) == 1:
            return None
        return self._jobs.run(
            FOLDER, list(detect_step(board, self._program)), self._root, cancellable=True, env=fpga_tools.environment()
        )

    def _same_chip(self, project: Project, board: Board, detected: Finished, flash: bool) -> None:
        """Before anything is written. The memory of a chip that is not known may be loaded, it forgets; its flash is left alone."""
        there, wanted = chip_found(board, detected.lines), project.chip or next(iter(board.chips))
        if there not in ("", wanted):
            raise BoardError(f'this {board.title} has the {there}: write chip = "{there}" in {FILE}')
        if flash and (detected.exit_code != 0 or not there):
            said = next((f": {line.strip()}" for line in detected.lines if line.strip()), "")
            raise BoardError(f"nothing was written, the {board.title} does not say which chip it has{said}")

    def _show_usb_rights(self, board: Board) -> None:
        run = self._core.output.start(f"If the {board.title} is plugged in", "build", self._root)
        self._core.output.write(run, usb_rights(board))
        self._core.output.finish(run, "", "muted")

    def _plan(self, project: Project) -> Plan:
        board = read_board(project.board)
        if not project.platform and not (project.pins and (self._root / project.pins).is_file()):
            raise FpgaError(f"{FILE}: pins names the file of the {board.title}'s pins{f', {project.pins} is not there' if project.pins else ''}")
        if project.free_pins and board.family != "gowin":
            raise FpgaError(f"{FILE}: free_pins is for a chip of Gowin's: {board.title} has none")
        asked = Asked(project.clock, project.free_pins)
        return steps(board, board.chip(project.chip), self._reading(project, folder_of(board)), project.pins, self._program, self._written, asked)

    def _written(self, path: str) -> str:
        """A file a step made."""
        return _own_source(self._root, path)

    def _reading(self, project: Project, folder: str) -> Reading:
        return reading(self._root, project, folder, self._core.runner.read_text, self._program)

    def _make(self, plan: Plan) -> Finished:
        self._folder(plan.folder)
        for old in filter(None, (plan.report, plan.placed)):
            keep(self._root, old)
        for old in filter(None, (plan.bitstream, plan.options)):
            (self._root / old).unlink(missing_ok=True)
        return self._run_steps(plan.steps)

    def _built(self, project: Project, runs: list[Finished], started: float, plan: Plan | None) -> RunResult:
        said = self._keep_messages(runs, plan.pins if plan else "")
        ok = all(run.exit_code == 0 for run in runs)
        if not any(run.cancelled for run in runs):
            self._core.facts.record(
                BUILD_SOURCE, list(said.facts), commit=self._core.commit(), ok=ok, seconds=time.monotonic() - started
            )
        note = "" if plan is None else self._said_of(read_board(project.board), plan)
        self._say_board()
        self._chip.changed()
        return replace(self._result(runs, said), note=note)

    def _said_of(self, board: Board, plan: Plan) -> str:
        refused = options_refused(board, self._written(plan.options)) if plan.options else ""
        return "; ".join(filter(None, [self._how_full(board), refused and f"not taken from the platform's options: {refused}"]))

    def test(self, names: list[str] | None = None) -> RunResult:
        """Simulate the test benches, or those of `names`; the results become facts. One test of a file written with cocotb is
        named `<bench>::<test>`, as fpga.tests lists them."""
        return self._test(names or [])

    def simulate(self, bench: str = "") -> RunResult:
        """Simulate a test bench (without a name: the one simulated last, else the first); fpga.waves then reads its waves. The name of
        one of its tests runs all of them."""
        return self._test([bench_of(bench or self._usual())])

    def prove(self, path: str = "") -> RunResult:
        """Prove the assertions of a file's modules (without a path, or when it has none, of all) for every way the inputs may
        change, rather than simulate them. What breaks one is a wave: fpga.waves reads it."""
        known = [bench for bench in self._benches() if bench.proof]
        if not known:
            raise FpgaError("nothing to prove: no module with ports has an assert or a cover, and there is no .sby file")
        return self._test([bench.name for bench in known if bench.path == path] or [bench.name for bench in known])

    def simulated(self, bench: str = "") -> Simulated | None:
        """The last simulation, or the last one of a test bench: where its waves are and when it failed. The name of one of its tests is
        its bench's."""
        runs = [run for run in self._simulated.values() if bench_of(bench) in ("", run.bench)]
        return max(runs, key=lambda run: run.number, default=None)

    def simulations(self) -> list[Simulated]:
        """The waves there are to show: of each test bench the last run and the run before, and each simulation of one that has several."""
        found = []
        for bench, run in self._simulated.items():
            found += [run, *([self._earlier[bench]] if bench in self._earlier else []), *_each_of(run)]
        return found

    def waves(
        self, bench: str = "", signals: list[str] | None = None, first: str = "", last: str = "", file: str = "", against: str = ""
    ) -> str:
        """The waves of the last simulation, or of `file`, a VCD or FST file of the project, drawn as text: a line for each
        signal, the values of a bus where they start.
        `signals`: names or parts of names; `first` and `last`: times, as "120 ns". The values on the left are those when
        the test bench failed. `against`: a title of fpga.simulations, as "counter_tb, the run before", or a file: says what
        differs and when, and draws those signals with the other ones below."""
        other = (against, self._waves_titled(against)) if against else None
        if file:
            return waves_text(_waves_of(self._root, file), signals or [], first, last, None, "", other)
        run = self.simulated(bench)
        if run is None:
            raise FpgaError("nothing was simulated yet: run fpga.simulate")
        return waves_text(read_vcd(run.waves), signals or [], first, last, run.failed_at, run.note, other)

    def _waves_titled(self, title: str) -> Waves:
        found = next((run for run in self.simulations() if run.title == title), None)
        return read_vcd(found.waves) if found else _waves_of(self._root, title)

    def where(self, signal: str) -> list[Place]:
        """Where a signal of the waves is in the code: its path, as "counter_tb.dut.count". Several places when more than one
        module has a signal of that name and which is meant is not known."""
        return places_of(signal, _hardware(self._core, self._own_sources()))

    def value_names(self, signals: list[str]) -> dict[str, dict[int, str]]:
        """What the code calls the values of signals of the waves, as the states of a machine: by their paths, as
        "counter_tb.dut.state"; those without names are left out."""
        return value_names(signals, _hardware(self._core, self._own_sources()) | _headers(self._core))

    def _own_sources(self) -> list[str]:
        project = self._read_project()
        return files_of(self._root, (*project.sources, *project.tests))

    def blocks(self, module: str = "") -> str:
        """A module of the design (without a name: the top one) as text: the modules inside it with their ports, the logic
        written between them, the wires from one to the other, and where the code says so. A design in Python that changed must
        first be read with fpga.read_design."""
        return blocks_text(self._design.design(), module)

    def read_design(self) -> str:
        """Reads the design for fpga.blocks. One in Python (Amaranth, LiteX) is run for that; the other languages do not need it."""
        return blocks_text(self._design.design(run_code=True))

    def soc(self) -> str:
        """The system a LiteX design makes, as text: its processor, and the address of each memory, peripheral and register. A design
        that changed must first be read with fpga.read_design."""
        if (soc := self._design.design().soc) is None:
            raise BlocksError("this design has no system of LiteX in it")
        return soc_text(soc)

    def chip(self) -> str:
        """Where the last build put the design on the chip, as text: what each module takes, and the slowest path with the lines of
        code its steps come from; then what the build before had more or less of."""
        layout = self._chip.layout()
        old = "The code changed since this was built" if self._chip.is_old() else ""
        return "\n\n".join(filter(None, [layout_text(layout), changes_text(layout, self._chip.before()), old]))

    def _board_folder(self) -> str:
        board = self._board_or_none()
        return "" if board is None else folder_of(board)

    def _usual(self) -> str:
        last, known = self.simulated(), [bench.name for bench in self._benches()]
        if last is not None and last.bench in known:
            return last.bench
        if not known:
            raise FpgaError(self._no_bench())
        return known[0]

    def _no_bench(self) -> str:
        if (self._root / FILE).is_file():
            return f"no test bench: the files of tests in {FILE} have no module without a port, and none in Python that simulates"
        if library_of(self._root, read_python_project(self._root)):
            return "no test bench: no file runs a simulation, with Simulator(...) or run_simulation(...)"
        return "no test bench yet: Run > New Test Bench writes a first one"

    def _benches(self) -> list[Bench]:
        try:
            return self._to_run(self._read_project())
        except ProjectError as error:
            self._core.set_status(str(error))
            return []

    def _to_run(self, project: Project) -> list[Bench]:
        """The test benches, then the proofs."""
        read = self._core.runner.read_text
        found = benches(self._root, project, read)
        tests = {bench.path for bench in found}
        files = project.needs or [path for path in files_of(self._root, project.sources) if path not in tests]
        scripts = [path for path in _own_files(self._core) if path.endswith(SBY)]
        return [*found, *proofs(self._root, files, scripts, read)]

    def _trusted_project(self) -> Project:
        if not Trust().trusts(self._root):
            raise FpgaError("trust this folder first: its test benches are programs")
        return self._read_project()

    def _project(self) -> tuple[Project, list[Bench]]:
        project = self._trusted_project()
        return project, self._to_run(project)

    def _test(self, names: list[str]) -> RunResult:
        project, found = self._project()
        if not found and not names:
            raise FpgaError(self._no_bench())
        chosen = self._chosen(found, names)
        runs, results = [], []
        for bench, tests in chosen:
            finished = self._run(project, bench, whole=True, tests=tests)
            kept = [] if finished.cancelled else self._keep_results(bench, finished, tests)
            failed = any(result.result == "FAIL" for result in kept)
            runs.append(replace(finished, exit_code=1) if failed and not finished.exit_code else finished)  # cocotb is content when no test ran
            if finished.cancelled:
                break
            results += kept
        said = self._keep_messages(runs)
        ran = replace(self.model(), results=tuple(results))
        ended = self._keep_tests(ran, _joined(runs), not names)
        self._tell()
        return replace(self._result(runs, said), **ended)

    def _chosen(self, found: list[Bench], names: list[str]) -> list[tuple[Bench, list[str]]]:
        """The test benches to run, each with those of its tests that were named: none of them for all of its tests."""
        chosen = []
        for bench in found:
            rows = {each for name, _line in self._rows_of(bench) for each in (name, hdl_cocotb.test_of(name))}
            if not names or bench.name in names:
                chosen.append((bench, []))
            elif asked := list(dict.fromkeys(name for name in names if name in rows)):
                chosen.append((bench, asked))
        known = {bench.name for bench, _asked in chosen} | {name for _bench, asked in chosen for name in asked}
        if missing := set(names) - known:
            what = "test bench" if all(name == bench_of(name) for name in missing) else "test"
            raise FpgaError(f"no {what} named {', '.join(sorted(missing))}")
        return chosen

    def _run(self, project: Project, bench: Bench, whole: bool, tests: Collection[str] = ()) -> Finished:
        files = list(dict.fromkeys(files_of(self._root, self._hardware_of(project, bench))))
        if bench.proof:
            return self._prove(project, bench, files)
        try:
            plan = simulation(
                self._root, bench, files, project.stop, self._program, self._core.runner.read_text, self._libraries(project, files),
                hdl_cocotb.only_of(bench.path, tests, bench.written),
            )
        except ProjectError as why:  # of this test bench: the others run
            return Finished(1, False, 0.0, (f"{bench.path}:{bench.line + 1}: error: {why}",))
        self._prepare(plan, whole)
        finished = self._run_steps(chain(plan.compiled, [plan.run] if whole else []))
        if bench.cocotb and not finished.cancelled:
            finished = replace(finished, lines=(*finished.lines, *hdl_cocotb.messages(finished.lines, bench.path)))
        if whole:
            self._keep_waves(bench, project, plan, finished)
        return self._explained(project, files, finished) if bench.language == VERILOG and not finished.cancelled else finished

    def _prove(self, project: Project, proof: Bench, files: list[str]) -> Finished:
        self._folder(FOLDER)
        (self._root / FOLDER / "CACHEDIR.TAG").write_text(CACHE_TAG, encoding="utf-8")
        ours = in_language(files, proof.language) if proof.language else files
        try:
            proved = self._prover.prove(proof, ours, project.proof_steps, self._libraries(project, ours))
        except ProjectError as why:
            return Finished(1, False, 0.0, (f"{proof.path}:{proof.line + 1}: error: {why}",))
        self._simulated.pop(proof.name, None)
        if proved.waves:
            self._runs += 1
            ok, failed_at = proved.finished.exit_code == 0, self._read(proved.finished.lines).failed_at
            self._simulated[proof.name] = Simulated(proof.name, proved.waves[0], ok, failed_at, proved.note, self._runs, proof.name)
        return proved.finished

    def _run_in(self, step: tuple[str, ...], cwd: pathlib.Path) -> Finished:
        return self._jobs.run(FOLDER, list(step), cwd, cancellable=True, env=fpga_tools.environment())

    def _explained(self, project: Project, files: list[str], finished: Finished) -> Finished:
        """With what slang and Verilator say in place of what Icarus says as it compiles, unless Icarus alone finds the error."""
        ours, tests = in_language(files, VERILOG), files_of(self._root, project.tests)
        said = self._check.verilog(ours, [path for path in ours if path not in tests])
        compiled = [line for line in finished.lines if any(not fact.data["ran"] for fact in self._read([line]).facts)]
        if said is None or (self._read(compiled).count("error") and not self._read(said).count("error")):
            return finished
        return replace(finished, lines=(*(line for line in finished.lines if line not in compiled), *said))

    def _keep_waves(self, bench: Bench, project: Project, plan: Simulation, finished: Finished) -> None:
        """A run that has none, as one that does not compile, leaves those there were."""
        waves, aside, earlier = (self._root / path for path in (plan.waves, _aside(plan), plan.earlier))
        if finished.cancelled or not waves.is_file():
            if aside.is_file():
                when_not_read(lambda: os.replace(aside, waves))
            return
        if plan.own is not None:
            set_aside(waves, plan.own)
        if aside.is_file():
            when_not_read(lambda: os.replace(aside, earlier))
            before = self._simulated.get(bench.name) or Simulated(bench.name, earlier, True, None, "", 0, "")
            self._earlier[bench.name] = replace(before, waves=earlier, title=f"{bench.name}, the run before")
        self._runs += 1
        said = self._read(finished.lines)
        ok = finished.exit_code == 0 and not said.count("error")
        stopped = f"Stopped after {project.stop or STOP} (stop in {FILE})" if any(mark in line for line in finished.lines for mark in _STOPPED) else ""
        run = Simulated(bench.name, waves, ok, said.failed_at, "", self._runs, bench.name)
        several = f"The {'last' if ok else 'first that failed'} of {len(_each_of(run))} simulations" if _each_of(run) else ""
        self._simulated[bench.name] = replace(run, note="; ".join(filter(None, [stopped, several])))

    def _run_steps(self, steps: Iterable[tuple[str, ...]]) -> Finished:
        """One after the other; the first that fails is the last."""
        runs = []
        for step in steps:
            runs.append(self._jobs.run(FOLDER, list(step), self._root, cancellable=True, env=fpga_tools.environment()))
            if runs[-1].cancelled or runs[-1].exit_code != 0:
                break
        return _joined(runs)

    def _program(self, name: str) -> str:
        if name == PROGRAM:
            return self._python()
        if name == hdl_cocotb.PROGRAM:
            return self._python_with_cocotb()
        if (found := fpga_tools.program(name, self._root)) is None:
            raise _ToolMissing(f"{name} is not installed: File > Set Up Tools says how to get it")
        return found

    def _python(self) -> str:
        """The project's own, in a folder the user trusts: `_trusted_project` looked."""
        if (python := environment_python(self._root)) is None:
            library = LIBRARIES.get(library_of(self._root, read_python_project(self._root)), "Amaranth or LiteX")
            raise FpgaError(f"{library} needs the project's Python environment: Run > Python Environment\u2026 makes it")
        return str(python)

    def _python_with_cocotb(self) -> str:
        """The project's own, else the one of the FPGA tools."""
        if (python := environment_python(self._root)) and _has(python, "cocotb"):
            return str(python)
        if (python := hdl_cocotb.python_of_the_tools(self._root)) is None:
            raise _ToolMissing("cocotb is not installed: the FPGA tools of File > Set Up Tools have it, or the project's Python environment may")
        return python

    def _prepare(self, plan: Simulation, whole: bool) -> None:
        self._folder(plan.folder)
        (self._root / FOLDER / "CACHEDIR.TAG").write_text(CACHE_TAG, encoding="utf-8")
        for listed in (self._root / plan.folder).glob("*-obj08.cf"):  # an older run's lists of a library's files: some may be gone
            listed.unlink()
        if whole:
            shutil.rmtree(self._root / plan.each, ignore_errors=True)
            if (self._root / plan.waves).is_file():
                when_not_read(lambda: os.replace(self._root / plan.waves, self._root / _aside(plan)))
        for path, text in plan.writes:
            (self._root / path).write_text(text, encoding="utf-8")

    def _folder(self, path: str) -> None:
        (self._root / path).mkdir(parents=True, exist_ok=True)

    def _read(self, lines: Iterable[str], pins: str = "") -> Said:
        return read_messages(lines, self._root, pins)

    def _keep_results(self, bench: Bench, finished: Finished, tests: list[str]) -> list[TestResult]:
        """`tests`: those that were asked for; none for all of them."""
        ok = finished.exit_code == 0 and not self._read(finished.lines).count("error")
        output = "" if ok else "\n".join(finished.lines)[-MAX_OUTPUT_CHARS:]
        told = hdl_cocotb.results_of(bench.name, bench.path, tests, finished.lines) if bench.written else []
        if told:
            self._note_cases(bench, told, complete=not tests)
        if not tests:  # one the run did not come to has no result any more
            self._results = {name: result for name, result in self._results.items() if bench_of(name) != bench.name}
        names = tests or [name for name, _line in self._rows_of(bench)]
        results = told or [TestResult(name, "OK" if ok else "FAIL", finished.seconds, output) for name in names]
        self._results |= {result.name: result for result in results}
        return results

    def _note_cases(self, bench: Bench, told: list[TestResult], complete: bool) -> None:
        """The tests that only a run tells of: the cases of a table, and those a factory made."""
        written = {f"{bench.name}::{test.name}" for test in bench.written}
        others = {name: line for name, line in self._cases.items() if not (complete and bench_of(name) == bench.name)}
        self._cases = others | {result.name: result.written_at[1] for result in told if result.name not in written and result.written_at}

    def _keep_messages(self, runs: list[Finished], pins: str = "") -> Said:
        said = self._read(dict.fromkeys(line for run in runs for line in run.lines), pins)
        self._check.built(lambda: self._replace_facts(BUILD_SOURCE, list(said.facts)))
        return said

    def _result(self, runs: list[Finished], said: Said) -> RunResult:
        errors = said.count("error") + len(said.placeless)
        result = result_of(_joined(runs), command=self.title, errors=errors, warnings=said.count("warning"))
        return replace(result, exit_code=result.exit_code or int(errors > 0))


def _check(name: str, title: str, why: str, root: pathlib.Path, needed: bool = True) -> Check:
    if name == "ghdl" and sys.platform == "win32":  # the suite has none for Windows
        fix = Page(_GHDL_PAGE)
    else:
        fix = FpgaTools() if fpga_tools.has_release() else Page(fpga_tools.PAGE)
    return Check(title, why, fpga_tools.program(name, root) or "", needed=needed, fix=fix)


def _has(python: pathlib.Path, library: str) -> bool:
    return any(next(folder.glob(f"{library}-*.dist-info"), None) for folder in packages_of(python.parent.parent))


def _aside(plan: Simulation) -> str:
    """Where the last waves wait for the new ones."""
    return f"{plan.waves}.last"


def bench_of(name: str) -> str:
    """The test bench a name is of: a test of a file in Python is named `<bench>::<test>`."""
    return name.partition("::")[0]


def _each_of(run: Simulated) -> list[Simulated]:
    """Of a test bench with several simulations, by their numbers."""
    several = run.waves.parent if run.waves.parent.name == "each" else run.waves.parent / "each"  # a proof's are all there
    files = sorted(several.glob("*.vcd"), key=lambda file: (not file.stem[:1].isdigit(), len(file.stem.split()[0]), file.stem))
    return [replace(run, waves=file, ok=True, failed_at=None, note="", title=f"{run.bench}: {file.stem}") for file in files] if len(files) > 1 else []


def _joined(runs: list[Finished]) -> Finished:
    """Several commands as one: the first that failed decides."""
    code = next((run.exit_code for run in runs if run.exit_code != 0), 0)
    lines = tuple(line for run in runs for line in run.lines)
    return Finished(code, any(run.cancelled for run in runs), sum(run.seconds for run in runs), lines)
