"""FPGA projects (fpga.toml): their test benches run by a simulator, through the same jobs, facts and Tests panel as a
Meson or CMake build. A test bench is a test, and leaves its waves."""

from __future__ import annotations

import pathlib
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace

from candide.core import fpga_tools
from candide.core.setup import Check, FpgaTools, Page
from candide.core.trust import Trust
from candide.core.vcd import Waves, read_vcd
from candide.core.workspace import BuildFolder
from candide.plugins.build_model import MAX_OUTPUT_CHARS, BuildModel, Test, TestResult
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.fpga_boards import (
    Board, BoardError, Plan, chip_found, detect_step, load_steps, programs as board_programs, read_board, report_text, steps, usb_rights,
)
from candide.plugins.hdl_blocks import blocks_text
from candide.plugins.hdl_design import HdlDesign
from candide.plugins.hdl_messages import Moment, Said, read_messages
from candide.plugins.hdl_project import (
    FILE, Bench, Project, ProjectError, benches, files_of, is_source, is_vhdl, read_project, top_is_vhdl,
)
from candide.plugins.hdl_simulation import FOLDER, Simulation, programs, simulation
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.waves_text import waves_text

_CACHE_TAG = "Signature: 8a477f597d28d172789f06886806bc55\n# Made by Candide: it can be deleted.\n"
_STOPPED = ("simulation stopped by --stop-time", "Stopped after ")


_SIMULATORS = (  # whether for VHDL, the program, and how it is presented
    (True, "ghdl", "GHDL", "Runs the test benches in VHDL"),
    (False, "iverilog", "Icarus Verilog", "Runs the test benches in Verilog"),
)
_GHDL_PAGE = "https://github.com/ghdl/ghdl/releases"


def activate(core):
    root = core.workspace.root
    if not (root / FILE).is_file() or any((root / other).is_file() for other in ("meson.build", "CMakeLists.txt")):
        return None
    return FpgaPlugin(core).stop


class FpgaError(ValueError):
    """What was asked cannot be done; the message says why."""


@dataclass(frozen=True)
class Simulated:
    """A test bench's last run."""

    bench: str
    waves: pathlib.Path
    ok: bool
    failed_at: Moment | None
    note: str
    number: int  # of the run: another one has other waves


class FpgaBuild:
    name = "fpga"

    def folders(self) -> list[BuildFolder]:
        return []  # none to choose or to set up


class FpgaPlugin(BuildPlugin):
    title = "FPGA"
    file = FILE

    def __init__(self, core):
        self._root = core.workspace.root
        self._results: dict[str, TestResult] = {}
        self._simulated: dict[str, Simulated] = {}
        self._runs = 0
        super().__init__(core, FpgaBuild())
        for name, function in (("load", self.load), ("write_flash", self.write_flash)):
            core.commands.command(f"fpga.{name}", always_asks=True)(function)
        core.board = self._board_title()
        self._unwatch = core.workspace.observe(self._files_changed)
        core.tool_checks.append(self._tool_checks)
        self._design = core.hdl_design = HdlDesign(self._root, core.runner, self._trusted_project, self._program)

    def stop(self) -> None:
        self._unwatch()
        self._design.stop()
        super().stop()

    def _tool_checks(self) -> list[Check]:
        """The simulators of the languages its test bench are written in."""
        used = {bench.is_vhdl for bench in self._benches()}
        simulators = [_check(name, title, why, self._root) for vhdl, name, title, why in _SIMULATORS if vhdl in used]
        board = self._board_or_none()
        if board is None:
            return [*simulators, _check("yosys", "Yosys", "Reads the design for its diagram", self._root, needed=False)]
        why = f"Builds for the {board.title} and loads it"
        return simulators + [_check(name, "Yosys" if name == "yosys" else name, why, self._root) for name in board_programs(board)]

    def _board_or_none(self) -> Board | None:
        try:
            name = read_project(self._root).board
            return read_board(name) if name else None
        except (ProjectError, BoardError):
            return None  # said when it is built

    def _board_title(self) -> str:
        board = self._board_or_none()
        return "" if board is None else board.title

    def _files_changed(self, paths: set[str]) -> None:
        if any(path == FILE or is_source(path) for path in paths):
            self._core.board = self._board_title()
            self._design.changed()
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
            "waves": (self.waves, False),
            "blocks": (self.blocks, False),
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
        plan = self._plan(project) if project.board and all(run.exit_code == 0 for run in runs) else None
        if plan is not None:
            runs.append(self._make(plan))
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
        if not project.pins or not (self._root / project.pins).is_file():
            raise FpgaError(f"{FILE}: pins names the file of the {board.title}'s pins{f', {project.pins} is not there' if project.pins else ''}")
        files = files_of(self._root, project.sources)
        vhdl = top_is_vhdl(self._root, project, files, self._core.runner.read_text)
        top = project.top.lower() if vhdl else project.top  # GHDL names what it makes in lower case
        return steps(board, board.chip(project.chip), top, [path for path in files if is_vhdl(path) == vhdl], vhdl, project.pins, self._program)

    def _make(self, plan: Plan) -> Finished:
        self._folder(plan.folder)
        for old in (plan.bitstream, plan.report):
            (self._root / old).unlink(missing_ok=True)
        return self._run_steps(plan.steps)

    def _built(self, project: Project, runs: list[Finished], started: float, plan: Plan | None) -> RunResult:
        said = self._keep_messages(runs, project.pins)
        ok = all(run.exit_code == 0 for run in runs)
        if not any(run.cancelled for run in runs):
            self._core.facts.record(
                BUILD_SOURCE, list(said.facts), commit=self._core.commit(), ok=ok, seconds=time.monotonic() - started
            )
        note = "" if plan is None else report_text(self._core.runner.read_text(self._root / plan.report) or "", plan.logic)
        return replace(self._result(runs, said), note=note)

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

    def waves(self, bench: str = "", signals: list[str] | None = None, first: str = "", last: str = "") -> str:
        """The waves of the last simulation, drawn as text: a line for each signal, the values of a bus where they start.
        `signals`: names or parts of names; `first` and `last`: times, as "120 ns". The values on the left are those when
        the test bench failed."""
        run = self.simulated(bench)
        if run is None:
            raise FpgaError("nothing was simulated yet: run fpga.simulate")
        return waves_text(self._read_waves(run), signals or [], first, last, run.failed_at, run.note)

    def blocks(self, module: str = "") -> str:
        """A module of the design (without a name: the top one) as text: the modules inside it with their ports, the logic
        written between them, the wires from one to the other, and where the code says so."""
        return blocks_text(self._design.design(), module)

    def _read_waves(self, run: Simulated) -> Waves:
        return read_vcd(run.waves)

    def _usual(self) -> str:
        last, known = self.simulated(), self.tests()
        if last is not None and last.bench in known:
            return last.bench
        if not known:
            raise FpgaError(f"no test bench: the files of tests in {FILE} have no module without a port")
        return known[0]

    def _benches(self) -> list[Bench]:
        try:
            return benches(self._root, read_project(self._root), self._core.runner.read_text)
        except ProjectError as error:
            self._core.set_status(str(error))
            return []

    def _trusted_project(self) -> Project:
        if not Trust().trusts(self._root):
            raise FpgaError("trust this folder first: its test benches are programs")
        return read_project(self._root)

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
        plan = simulation(bench, files, project.stop, self._program)
        self._prepare(plan, whole)
        finished = self._run_steps(plan.steps if whole else plan.steps[:-1])
        if whole and not finished.cancelled and (self._root / plan.waves).is_file():
            self._runs += 1
            said = self._read(finished.lines)
            ok = finished.exit_code == 0 and not said.count("error")
            stopped = f"Stopped after {project.stop} (stop in {FILE})" if any(mark in line for line in finished.lines for mark in _STOPPED) else ""
            self._simulated[bench.name] = Simulated(bench.name, self._root / plan.waves, ok, said.failed_at, stopped, self._runs)
        return finished

    def _run_steps(self, steps: Iterable[tuple[str, ...]]) -> Finished:
        """One after the other; the first that fails is the last."""
        runs = []
        for step in steps:
            runs.append(self._jobs.run(FOLDER, list(step), self._root, cancellable=True, env=fpga_tools.environment()))
            if runs[-1].cancelled or runs[-1].exit_code != 0:
                break
        return _joined(runs)

    def _program(self, name: str) -> str:
        if (found := fpga_tools.program(name, self._root)) is None:
            raise FpgaError(f"{name} is not installed: File > Set Up Tools says how to get it")
        return found

    def _prepare(self, plan: Simulation, whole: bool) -> None:
        self._folder(plan.folder)
        (self._root / FOLDER / "CACHEDIR.TAG").write_text(_CACHE_TAG, encoding="utf-8")
        (self._root / plan.library).unlink(missing_ok=True)
        if whole:
            (self._root / plan.waves).unlink(missing_ok=True)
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
        self._replace_build_facts(list(said.facts))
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


def _joined(runs: list[Finished]) -> Finished:
    """Several commands as one: the first that failed decides."""
    code = next((run.exit_code for run in runs if run.exit_code != 0), 0)
    lines = tuple(line for run in runs for line in run.lines)
    return Finished(code, any(run.cancelled for run in runs), sum(run.seconds for run in runs), lines)
