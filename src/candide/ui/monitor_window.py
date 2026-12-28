"""The Monitor panel: what each program Candide started uses, the curves of the chosen one."""

from __future__ import annotations

import sys
import threading
import time

from candide.core.shared_memory import COUNTED_IN_EACH
from candide.core.usage import Alert, Program, size
from candide.ui import panel_icons

PANEL = "monitor"
_COLUMNS = (("Program", 150), ("CPU", 64), ("Memory", 80), ("Peak", 80), ("Disk", 80), ("Processes", 76), (" ", 130))
_STOP = "Stop it and what it started"
_DEBUG = "Debug it"
_PROFILE = "Profile it for ten seconds"
_DAYS = "Its peaks over the days"


class ProgramTable:
    """What prism.table_field reads."""

    def __init__(self) -> None:
        self.programs: list[Program] = []
        self._cells: list[tuple[str, ...]] = []

    def show(self, programs: list[Program], now: float) -> None:
        self.programs, self._cells = programs, [cells(program, now) for program in programs]

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._cells)

    def header(self, col: int) -> str:
        return _COLUMNS[col][0]

    def column_width(self, col: int) -> float:
        return _COLUMNS[col][1]

    def align_right(self, col: int) -> bool:
        return 1 <= col <= 5

    def cell_text(self, row: int, col: int) -> str:
        return self._cells[row][col] if row < len(self._cells) else ""


def cells(program: Program, now: float) -> tuple[str, ...]:
    if program.ended is not None:
        ago = f"ended {_minutes(now - program.ended)} ago"
        return program.name, "", "", _mb(program.peak_memory), _disk(program), "", ago
    mostly = f"mostly {program.busiest}" if program.busiest and program.busiest != program.name else ""
    return (
        program.name, f"{program.cpu:.0f}%", _mb(program.memory), _mb(program.peak_memory), _disk(program),
        str(program.processes), mostly,
    )


def _disk(program: Program) -> str:
    return _mb(program.disk) if program.disk else ""


def _mb(memory: int) -> str:
    return f"{memory / 1e6:.0f} MB"  # one unit, so that a column sorts and compares


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min" if seconds >= 60 else f"{seconds:.0f} s"


class MonitorSide:
    """Held by the window; its fields are `mo_*`."""

    def __init__(self, window, monitor):
        self.w, self._monitor = window, monitor
        self._chosen: tuple[int, float] | None = None  # pid and start of the program drawn; None: all together
        w = window
        w.mo_rows.observe_selection(self._selected)
        w.mo_menu.on_open(self._menu)
        w.mo_menu.on_choice(self._choose)
        w.mo_all.observe(lambda _clicks: setattr(w.mo_rows, "selection", []))
        self._unsubscribe = monitor.observe(lambda alerts: w._post(lambda: self._read(alerts)))
        w.core.panels.add(PANEL, "Monitor", self.build, area="bottom", icon=panel_icons.MONITOR)
        self._draw()

    def close(self) -> None:
        self._unsubscribe()

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.mo_title), vb.visible_if(w.mo_one, lambda: vb.widget(w.mo_all)), vb.spacer(), vb.widget(w.mo_machine))),
                vb.split(
                    [
                        lambda: (vb.table(w.mo_rows, stretch=0), vb.context_menu(w.mo_menu)),
                        lambda: vb.canvas(w.mo_cpu),
                        lambda: vb.canvas(w.mo_memory),
                    ],
                    sizes=[640, 360, 360],
                ),
            )
        )

    def _read(self, alerts: list[Alert]) -> None:
        if self.w._closed:
            return
        self._draw()
        for alert in alerts:
            self.w.status.value = f"{alert.title}: {alert.text}"
            self.w._news.mark(PANEL, f"{alert.title}: {alert.text}")
            self.w._news.tell("monitor", PANEL, alert.title, alert.text)

    def _draw(self) -> None:
        w, programs = self.w, self._monitor.programs()
        w.mo_source.show(programs, time.time())
        w.mo_rows.refresh()
        row = next((i for i, p in enumerate(programs) if (p.pid, p.started) == self._chosen), None)
        if row is None:
            self._chosen = None
        w.mo_rows.selection = [] if row is None else [row]
        machine = self._monitor.machine
        w.mo_machine.value = f"{size(machine.available)} of {size(machine.memory)} available, {machine.cores} cores"
        if not sys.platform.startswith("linux"):
            w.mo_machine.value += f"; {COUNTED_IN_EACH}"
        self._draw_curves(None if row is None else programs[row])

    def _draw_curves(self, program: Program | None) -> None:
        w = self.w
        w.mo_title.value = program.name if program else "Candide and its programs"
        w.mo_one.value = program is not None
        samples = list(program.samples) if program else self._monitor.samples(None)
        last = samples[-1][0] if samples else 0.0
        minutes = [(at - last) / 60 for at, _cpu, _memory in samples]
        for plot, label, values in (
            (w.mo_cpu, "CPU, % of a core", [cpu for _at, cpu, _memory in samples]),
            (w.mo_memory, "Memory, MB", [memory / 1e6 for _at, _cpu, memory in samples]),
        ):
            plot.replace_series(minutes, values, fill=True)
            plot.set_labels(x="minutes ago", y=label)
            plot.reset_view()

    def _program(self) -> Program | None:
        rows, programs = self.w.mo_rows.selection, self.w.mo_source.programs
        return programs[rows[0]] if rows and rows[0] < len(programs) else None

    def _selected(self, _rows) -> None:
        program = self._program()
        chosen = (program.pid, program.started) if program else None
        if chosen != self._chosen:
            self._chosen = chosen
            self._draw_curves(program)

    def _menu(self) -> list[str] | None:
        program = self._program()
        if program is None:
            return None
        return [_DAYS, *([_PROFILE, _DEBUG, _STOP] if program.ended is None and program.name != "Candide" else [])]

    def _choose(self, label: str) -> None:
        program = self._program()
        if label == _DAYS and program is not None:
            self.w._trends.show_detail("Memory peak per program", program.name)
        elif label == _PROFILE and program is not None:
            self.w._profile.profile_running(program.pid)
        elif label == _DEBUG and program is not None:
            self.w._debug.debug_pid(program.pid)
        elif label == _STOP and program is not None:
            self.w.status.value = f"Stopping {program.name}…"
            threading.Thread(target=self._stop_it, args=(program,), daemon=True).start()  # waits for its end

    def _stop_it(self, program: Program) -> None:
        try:
            self._monitor.end(program.pid)
            said = f"{program.name} was stopped"
        except ValueError:
            said = f"{program.name} had ended"
        self.w._post(lambda: setattr(self.w.status, "value", said))
