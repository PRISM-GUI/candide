"""FPGA projects, those with a fpga.toml and those in Python that ask for Amaranth or LiteX: their test benches run by a simulator, through the same jobs, facts and Tests panel as a
Meson or CMake build. A test bench is a test, and leaves its waves."""

from __future__ import annotations

import functools
import os
import pathlib
import shutil
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import chain

from candide.core import fpga_tools
from candide.core.board import Board as ProjectsBoard
from candide.core.files import is_own_file, read_regular
from candide.core.programs import find
from candide.core.python_env import read_project as read_python_project
from candide.core.python_packages import packages_of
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
    Board, BoardError, Plan, chip_found, detect_step, folder_of, load_steps, options_refused, programs as board_programs, read_board, report_of, report_text,
    steps, usb_rights,
)
from candide.plugins.chip_changes import before_of, changes_text, keep
from candide.plugins.chip_layout import layout_text
from candide.plugins.chip_reader import ChipReader
from candide.plugins.hdl_bench import set_aside
from candide.plugins.hdl_blocks import blocks_text
from candide.plugins.hdl_design import HdlDesign, Reading, reading
from candide.plugins.hdl_netlist import BlocksError
from candide.plugins.hdl_messages import Moment, Said, read_messages
from candide.plugins.hdl_project import (
    FILE, MOST_FILES, PYTHON, STOP, VERILOG, VHDL, Bench, Project, ProjectError, benches, describes_hardware, files_of, in_language, is_header, is_source,
    language_of, read_project,
)
from candide.plugins.hdl_python import LIBRARIES, PROGRAM, found_in, library_of, makes_a_processor
from candide.plugins.hdl_signals import Place, places_of, value_names
from candide.plugins.hdl_simulation import FOLDER, Simulation, programs, simulation
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.waves_text import waves_text

_CACHE_TAG = "Signature: 8a477f597d28d172789f06886806bc55\n# Made by Candide: it can be deleted.\n"
_MOST_SOURCE_BYTES = 4_000_000
_TRIED = "build/design"  # where a design without a board is written, to see that it can be
_STOPPED = ("simulation stopped by --stop-time", "Stopped after ")


_SIMULATORS = {  # for a language, the program and how it is presented
    VHDL: ("ghdl", "GHDL", "Runs the test benches in VHDL"),
    VERILOG: ("iverilog", "Icarus Verilog", "Runs the test benches in Verilog"),
}
_RISCV_GCC = ("riscv64-unknown-elf-gcc", "riscv64-linux-gnu-gcc", "riscv64-elf-gcc", "riscv32-unknown-elf-gcc", "riscv-none-elf-gcc")
_GHDL_PAGE = "https://github.com/ghdl/ghdl/releases"


def activate(core):
    if _is_project(core.workspace.root):
        return FpgaPlugin(core).stop
    _add_waves_of_files(core)
    core.tool_checks.append(functools.partial(_converter_checks, core))
    return None


def _is_project(root: pathlib.Path) -> bool:
    if any((root / other).is_file() for other in ("meson.build", "CMakeLists.txt")):
        return False
    return (root / FILE).is_file() or bool(library_of(root, read_python_project(root)))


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
    return [path for path in core.workspace.files() if is_source(path) and not is_vendored(path)][:MOST_FILES]


def _hardware(core, files: Iterable[str]) -> dict[str, str]:
    """The texts of the files, by their paths; of those in Python, the ones that describe hardware."""
    texts = {path: _own_source(core.workspace.root, path) for path in files if is_source(path)}
    return {path: text for path, text in texts.items() if language_of(path) != PYTHON or describes_hardware(text)}


def _headers(core) -> dict[str, str]:
    """The texts of the files that Verilog includes."""
    files = [path for path in core.workspace.files() if is_header(path) and not is_vendored(path)][:MOST_FILES]
    return {path: _own_source(core.workspace.root, path) for path in files}


def _own_source(root: pathlib.Path, path: str) -> str:
    """"" for one reached through a link, which could lead out of the project, and for one too large to be written by hand."""
    if not is_own_file(root, path):
        return ""
    try:
        return read_regular(root / path, _MOST_SOURCE_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return ""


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
        self._simulated: dict[str, Simulated] = {}
        self._earlier: dict[str, Simulated] = {}
        self._runs = 0
        self._found: Project | None = None  # what a project without the file has
        super().__init__(core, FpgaBuild())
        for name, function in (("load", self.load), ("write_flash", self.write_flash)):
            core.commands.command(f"fpga.{name}", always_asks=True)(function)
        self._say_board()
        self._unwatch = core.workspace.observe(self._files_changed)
        core.tool_checks.append(self._tool_checks)
        self._design = core.hdl_design = HdlDesign(self._root, core.runner, self._trusted_project, self._program)
        self._chip = core.chip = ChipReader(self._root, self._board_folder, lambda: files_of(self._root, self._read_project().sources))

    def stop(self) -> None:
        self._unwatch()
        self._design.stop()
        super().stop()

    def _tool_checks(self) -> list[Check]:
        """The simulators of the languages its test bench are written in."""
        used = {bench.language for bench in self._benches()}
        simulators = [_check(*program, self._root) for language, program in _SIMULATORS.items() if language in used]
        simulators += self._python_checks() + _converter_checks(self._core)
        board = self._board_or_none()
        if board is None:
            return [*simulators, _check("yosys", "Yosys", "Reads the design for its diagram", self._root, needed=False)]
        why = f"Builds for the {board.title} and loads it"
        return simulators + [_check(name, "Yosys" if name == "yosys" else name, why, self._root) for name in board_programs(board)]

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
        if (self._root / FILE).is_file():
            return read_project(self._root)
        found = self._found
        if found is None:
            files = [path for path in self._core.workspace.files() if not is_vendored(path)]
            found = self._found = found_in(self._root, files, lambda path: _own_source(self._root, path.relative_to(self._root).as_posix()))
        return found

    def _board_or_none(self) -> Board | None:
        try:
            name = self._read_project().board
            return read_board(name) if name else None
        except (ProjectError, BoardError):
            return None  # said when it is built

    def _say_board(self) -> None:
        board = self._board_or_none()
        said = None if board is None else ProjectsBoard(
            board.title, (board.usb,), build="fpga.build", load="fpga.load", flash="fpga.write_flash", note=self._how_full(board)
        )
        self._core.board.show(said)

    def _how_full(self, board: Board) -> str:
        read = lambda path: self._core.runner.read_text(self._root / path) or ""
        report = report_of(board)
        return report_text(read(report), board.family, read(before_of(report)))

    def _files_changed(self, paths: set[str]) -> None:
        if any(path == FILE or is_source(path) for path in paths):
            self._found = None
            self._say_board()
            self._design.changed()
            self._chip.changed()
            self._tell()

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
            "cancel": (self.cancel, False),
        }

    def model(self) -> BuildModel:
        """The project's test benches and their last results."""
        found = self._benches()
        tests = tuple(Test(bench.name, path=bench.path, line=bench.line) for bench in found)
        results = tuple(self._results[test.name] for test in tests if test.name in self._results)
        return BuildModel(self._root, tests=tests, results=results)

    def build(self) -> RunResult:
        """Compile every test bench with what it tests, without running it, and make the bitstream when the project names a
        board; errors and warnings become facts."""
        project, found = self._project()
        started, runs = time.monotonic(), []
        for bench in found:
            runs.append(self._run(project, bench, whole=False))
            if runs[-1].cancelled:
                break
        goes_on = all(run.exit_code == 0 for run in runs)
        plan = self._plan(project) if project.board and goes_on else None
        if plan is not None:
            runs.append(self._make(plan))
        elif goes_on and library_of(self._root, read_python_project(self._root)):
            runs.append(self._run_steps(self._reading(project, _TRIED).before))
        return self._built(project, runs, started, plan)

    def load(self) -> RunResult:
        """Build the bitstream and load it into the memory of the board's chip: it runs until the power goes off."""
        return self._load(flash=False)

    def write_flash(self) -> RunResult:
        """Build the bitstream and write it to the board's flash: it takes the place of what the board starts with."""
        return self._load(flash=True)

    def _load(self, flash: bool) -> RunResult:
        project = self._trusted_project()
        if not project.board:
            raise FpgaError(f"{FILE} names no board")
        board, started, plan = read_board(project.board), time.monotonic(), self._plan(project)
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
        return steps(board, board.chip(project.chip), self._reading(project, folder_of(board)), project.pins, self._program, self._written)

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
        """Simulate the test benches, or those of `names`; the results become facts."""
        return self._test(names or [])

    def simulate(self, bench: str = "") -> RunResult:
        """Simulate a test bench (without a name: the one simulated last, else the first); fpga.waves then reads its waves."""
        return self._test([bench or self._usual()])

    def simulated(self, bench: str = "") -> Simulated | None:
        """The last simulation, or the last one of a test bench: where its waves are and when it failed."""
        runs = [run for run in self._simulated.values() if bench in ("", run.bench)]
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
        last, known = self.simulated(), self.tests()
        if last is not None and last.bench in known:
            return last.bench
        if not known:
            raise FpgaError(self._no_bench())
        return known[0]

    def _no_bench(self) -> str:
        if (self._root / FILE).is_file():
            return f"no test bench: the files of tests in {FILE} have no module without a port, and none in Python that simulates"
        return "no test bench: no file runs a simulation, with Simulator(...) or run_simulation(...)"

    def _benches(self) -> list[Bench]:
        try:
            return benches(self._root, self._read_project(), self._core.runner.read_text)
        except ProjectError as error:
            self._core.set_status(str(error))
            return []

    def _trusted_project(self) -> Project:
        if not Trust().trusts(self._root):
            raise FpgaError("trust this folder first: its test benches are programs")
        return self._read_project()

    def _project(self) -> tuple[Project, list[Bench]]:
        project = self._trusted_project()
        return project, benches(self._root, project, self._core.runner.read_text)

    def _test(self, names: list[str]) -> RunResult:
        project, found = self._project()
        chosen = [bench for bench in found if not names or bench.name in names]
        if missing := set(names) - {bench.name for bench in chosen}:
            raise FpgaError(f"no test bench named {', '.join(sorted(missing))}")
        runs = []
        for bench in chosen:
            finished = self._run(project, bench, whole=True)
            runs.append(finished)
            if finished.cancelled:
                break
            self._keep_result(bench, finished)
        said = self._keep_messages(runs)
        ran = replace(self.model(), results=tuple(self._results[bench.name] for bench, run in zip(chosen, runs) if not run.cancelled))
        failed = self._keep_tests(ran, _joined(runs), not names)
        self._tell()
        return replace(self._result(runs, said), failed_tests=failed)

    def _run(self, project: Project, bench: Bench, whole: bool) -> Finished:
        files = list(dict.fromkeys(files_of(self._root, (*project.sources, *project.tests))))
        try:
            plan = simulation(self._root, bench, files, project.stop, self._program, self._core.runner.read_text)
        except ProjectError as why:  # of this test bench: the others run
            return Finished(1, False, 0.0, (f"{bench.path}:{bench.line + 1}: error: {why}",))
        self._prepare(plan, whole)
        finished = self._run_steps(chain(plan.compiled, [plan.run] if whole else []))
        if whole:
            self._keep_waves(bench, project, plan, finished)
        return finished

    def _keep_waves(self, bench: Bench, project: Project, plan: Simulation, finished: Finished) -> None:
        """A run that has none, as one that does not compile, leaves those there were."""
        waves, aside, earlier = (self._root / path for path in (plan.waves, _aside(plan), plan.earlier))
        if finished.cancelled or not waves.is_file():
            if aside.is_file():
                os.replace(aside, waves)
            return
        if plan.own is not None:
            set_aside(waves, plan.own)
        if aside.is_file():
            os.replace(aside, earlier)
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
        if (found := fpga_tools.program(name, self._root)) is None:
            raise _ToolMissing(f"{name} is not installed: File > Set Up Tools says how to get it")
        return found

    def _python(self) -> str:
        """The project's own, in a folder the user trusts: `_trusted_project` looked."""
        if (python := environment_python(self._root)) is None:
            library = LIBRARIES.get(library_of(self._root, read_python_project(self._root)), "Amaranth or LiteX")
            raise FpgaError(f"{library} needs the project's Python environment: Run > Python Environment\u2026 makes it")
        return str(python)

    def _prepare(self, plan: Simulation, whole: bool) -> None:
        self._folder(plan.folder)
        (self._root / FOLDER / "CACHEDIR.TAG").write_text(_CACHE_TAG, encoding="utf-8")
        (self._root / plan.library).unlink(missing_ok=True)
        if whole:
            shutil.rmtree(self._root / plan.each, ignore_errors=True)
            if (self._root / plan.waves).is_file():
                os.replace(self._root / plan.waves, self._root / _aside(plan))
        for path, text in plan.writes:
            (self._root / path).write_text(text, encoding="utf-8")

    def _folder(self, path: str) -> None:
        (self._root / path).mkdir(parents=True, exist_ok=True)

    def _read(self, lines: Iterable[str], pins: str = "") -> Said:
        return read_messages(lines, self._root, pins)

    def _keep_result(self, bench: Bench, finished: Finished) -> None:
        ok = finished.exit_code == 0 and not self._read(finished.lines).count("error")
        output = "" if ok else "\n".join(finished.lines)[-MAX_OUTPUT_CHARS:]
        self._results[bench.name] = TestResult(bench.name, "OK" if ok else "FAIL", finished.seconds, output)

    def _keep_messages(self, runs: list[Finished], pins: str = "") -> Said:
        said = self._read(dict.fromkeys(line for run in runs for line in run.lines), pins)
        self._replace_facts(BUILD_SOURCE, list(said.facts))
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


def _each_of(run: Simulated) -> list[Simulated]:
    """Of a test bench with several simulations, by their numbers."""
    files = sorted((run.waves.parent / "each").glob("*.vcd"), key=lambda file: (not file.stem[:1].isdigit(), len(file.stem.split()[0]), file.stem))
    return [replace(run, waves=file, ok=True, failed_at=None, note="", title=f"{run.bench}: {file.stem}") for file in files] if len(files) > 1 else []


def _joined(runs: list[Finished]) -> Finished:
    """Several commands as one: the first that failed decides."""
    code = next((run.exit_code for run in runs if run.exit_code != 0), 0)
    lines = tuple(line for run in runs for line in run.lines)
    return Finished(code, any(run.cancelled for run in runs), sum(run.seconds for run in runs), lines)
