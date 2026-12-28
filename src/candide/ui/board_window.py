"""The Board panel: the board the project is for, whether it is plugged in, building for it and loading it, and what it writes on its
serial port. It is there only in a project that has a board."""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable

from candide.core.ansi import strip_ansi
from candide.core.board import Board
from candide.core.serial_curves import Curves
from candide.core.serial_port import ENDINGS, SPEEDS, Port, is_plugged, port_of, ports
from candide.ui import panel_icons

PANEL = "board"
NO_PORT = "No serial port"
_LOOKS = 2.0  # seconds between two looks at what is plugged in
_PLUGGED = {True: "plugged in", False: "not plugged in", None: ""}


class BoardSide:
    """Held by the window; its fields are `bo_*`."""

    def __init__(self, window):
        self.w, self._serial = window, window.core.serial
        self._ports: list[Port] = []
        self._picked = ""  # the device the user chose; else the board's own is taken
        self._came: list[list[str]] = []  # not shown yet
        self._adding = threading.Lock()
        self._curves = Curves()
        self._closed = threading.Event()
        self._looker: threading.Thread | None = None
        w = window
        w.core.panels.add(PANEL, "Board", self.build, area="right", icon=panel_icons.BOARD)
        if w.core.board.now is None:
            w.core.panels.hold_back(PANEL)
        self.log = w._consoles.log_for(w.bo_lines, lambda: [w.core.workspace.root])
        w.bo_menu.on_choice(self._menu_chosen)
        w.bo_build.observe(lambda _clicks: self._run("build"))
        w.bo_load.observe(lambda _clicks: self.load())
        w.bo_choose.observe(lambda _clicks: w._arduino.choose_board())
        w.bo_flash.observe(lambda _clicks: self.write_flash())
        w.bo_listen.observe(lambda _clicks: self._serial.close() if self._serial.device else self._open())
        w.bo_curves.observe(lambda _clicks: self._draw_or_not(bool(w.bo_curves.checked)))
        w.bo_port.observe(self._port_picked)
        w.bo_speed.observe(lambda _speed: self._open_again())
        w.bo_ending.observe(lambda _clicks: self._next_ending())
        self._show_ending()
        w.bo_line.on_submit(self._send)
        self._stops = [w.core.board.observe(lambda: w._post(self.refresh)), self._serial.observe(self._said)]

    def start(self) -> None:
        self._write(list(self._serial.lines))  # of before this window
        self.refresh()
        self._show_serial()

    def close(self) -> None:
        self._closed.set()
        for stop in self._stops:
            stop()

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.bo_title), vb.spacer(), vb.widget(w.bo_plugged))),
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.bo_builds, lambda: vb.widget(w.bo_build)),
                        vb.visible_if(w.bo_loads, lambda: vb.widget(w.bo_load)),
                        vb.visible_if(w.bo_flashes, lambda: vb.widget(w.bo_flash)),
                        vb.visible_if(w.bo_choice, lambda: vb.widget(w.bo_choose)),
                    )
                ),
                vb.widget(w.bo_note),
                vb.vstack(lambda: self._build_serial(vb)),
            )
        )

    def _build_serial(self, vb) -> None:
        w = self.w
        vb.widget(w.bo_port)
        vb.hstack(lambda: (vb.widget(w.bo_speed), vb.widget(w.bo_listen), vb.visible_if(w.bo_numbers, lambda: vb.widget(w.bo_curves))))
        vb.visible_if(w.bo_drawn, lambda: vb.canvas(w.bo_plot))
        vb.log_view(w.bo_lines)
        vb.context_menu(w.bo_menu)
        vb.widget(w.bo_state)
        vb.hstack(lambda: (vb.widget(w.bo_unfinished), vb.widget(w.bo_line), vb.widget(w.bo_ending)))

    # The board

    @property
    def _board(self) -> Board | None:
        return self.w.core.board.now

    def refresh(self) -> None:
        """Logic thread: the project has a board, another one, or none any more; or it was built."""
        w, board = self.w, self._board
        w._menu_bar.refresh()
        w.bo_choice.value = w._menu_bar.needs()["boards"]
        if board is None:
            w.bo_title.value, w.bo_note.value = "This project names no board", ""
            w.bo_builds.value = w.bo_loads.value = w.bo_flashes.value = False
            return
        if w.bo_title.value != board.title:
            w.bo_title.value = board.title
            if str(board.speed) not in w.bo_speed.options:
                w.bo_speed.options = [str(each) for each in sorted({*SPEEDS, board.speed})]
            w.bo_speed.value = str(board.speed)
        w.bo_note.value = board.note
        w.bo_builds.value, w.bo_loads.value, w.bo_flashes.value = bool(board.build), bool(board.load), bool(board.flash)
        w.let_in_panel(PANEL)
        if self._looker is None:
            self._looker = threading.Thread(target=self._look, name="candide-board", daemon=True)
            self._looker.start()

    def load(self) -> None:
        self._run("load")

    def choose_board(self, then: Callable[[], object] | None = None) -> None:
        """Which board to build for: Zephyr's own, listed on a worker since that takes a second. `then` goes on with what was asked, once
        it is built."""
        self.w.status.value = "Listing the boards Zephyr has\u2026"
        asked = self.w._runner.submit(self.w.core.commands.run, "mcu.boards")
        asked.add_done_callback(lambda done: self.w._post(lambda: self._boards_read(done, then)))

    def _boards_read(self, done, then: Callable[[], object] | None) -> None:
        if self.w._closed or done.cancelled():
            return
        self.w.status.value = ""
        if (error := done.exception()) is not None:
            self.w.status.value = str(error)
            return
        rows = [(f"{each['title']}  {each['name']}", functools.partial(self._build_for, each["name"], then)) for each in done.result()]
        if rows:
            self.w._quick.choose(rows, "Build for which board?")
        else:
            self.w.status.value = "Zephyr has no board here: File > Set Up Tools says how to get it"

    def _build_for(self, board: str, then: Callable[[], object] | None) -> None:
        built = self.w._run_command("mcu.build_for", worker=self.w.core.builder, board=board)
        if then is not None:
            built.add_done_callback(lambda done: self.w._post(then) if done.exception() is None and done.result().exit_code == 0 else None)

    def write_flash(self) -> None:
        if self._board is not None:
            question = f"Write this design to the flash of the {self._board.title}? It takes the place of what the board starts with."
            self.w._terminals.ask(question, lambda: self._run("flash"))

    def _run(self, what: str) -> None:
        if (command := getattr(self._board, what, "")):
            self.w._run_command(command, worker=self.w.core.builder)

    def _look(self) -> None:
        """A thread of its own: what is plugged in, for as long as the window is there."""
        seen = None
        while not self._closed.is_set():
            board = self._board
            now = (is_plugged(board.usb), ports()) if board is not None else (None, [])
            if now != seen:
                seen = now
                self.w._post(lambda now=now: self._looked(*now))
            self._closed.wait(_LOOKS)

    def _looked(self, plugged: bool | None, there: list[Port]) -> None:
        self.w.bo_plugged.value = _PLUGGED[plugged]
        self._ports = there
        self._show_ports()

    # Its serial port

    def _show_ports(self) -> None:
        """The one in use stays, also while the board is away."""
        w, there = self.w, list(self._ports)
        wanted = self._serial.device or self._picked
        if self._serial.device and all(port.device != self._serial.device for port in there):
            there.append(Port(self._serial.device))
        self._ports = there
        chosen = next((port for port in there if port.device == wanted), None) or port_of(self._board.usb if self._board else (), there)
        options = [str(port) for port in there] or [NO_PORT]
        if chosen is None and there:
            options = [NO_PORT, *options]
        if w.bo_port.options != options:
            w.bo_port.options = options
        w.bo_port.value = str(chosen) if chosen else NO_PORT

    def _device(self) -> str:
        return next((port.device for port in self._ports if str(port) == self.w.bo_port.value), "")

    def _port_picked(self, _label) -> None:
        own = port_of(self._board.usb if self._board else (), self._ports)
        self._picked = "" if own is not None and self._device() == own.device else self._device()
        self._open_again()

    def _open(self) -> None:
        if not (device := self._device()):
            self.w.bo_state.value = "No serial port is there: plug the board in, or choose another port"
            return
        self._curves.begin()
        self._serial.open(device, int(self.w.bo_speed.value))

    def _open_again(self) -> None:
        """Another port or speed was chosen while one is open."""
        device, speed = self._device(), int(self.w.bo_speed.value)
        if self._serial.device and device and (device, speed) != (self._serial.device, self._serial.speed):
            self._curves.begin()
            self._serial.open(device, speed)

    def _next_ending(self) -> None:
        names, settings = list(ENDINGS), self.w.core.settings
        settings.set("serial_ending", names[(names.index(settings.current.serial_ending) + 1) % len(names)])
        self._show_ending()

    def _show_ending(self) -> None:
        self.w.bo_ending.text = ENDINGS[self.w.core.settings.current.serial_ending][0]

    def _send(self, line: str) -> None:
        try:
            self._serial.send(line, self.w.core.settings.current.serial_ending)
            self.w.bo_line.value = ""
        except OSError as error:
            self.w.bo_state.value = f"Not sent: {error}"

    def _said(self, lines: list[str]) -> None:
        """Any thread. What came is shown in one go: a board writes faster than a window draws."""
        with self._adding:
            waiting = bool(self._came)
            self._came.append(lines)
        if not waiting:
            self.w._post(self._show_said)

    def _show_said(self) -> None:
        with self._adding:
            came, self._came = self._came, []
        if self.w._closed:
            return
        self._write([line for lines in came for line in lines])
        self._show_serial()

    def _write(self, lines: list[str]) -> None:
        self.log.write(lines)
        if self._curves.add(strip_ansi(line) for line in lines):
            self.w.bo_numbers.value = True
            self._draw()

    def _draw_or_not(self, wanted: bool) -> None:
        self.w.bo_drawn.value = wanted
        self._draw()

    def _draw(self) -> None:
        if self.w.bo_drawn.value:
            self.w.bo_plot.replace_series([(places, values, None, name) for name, places, values in self._curves.series()])

    def _show_serial(self) -> None:
        w = self.w
        w.bo_listen.text = "Close" if self._serial.device else "Open"
        w.bo_state.value = self._serial.state
        w.bo_unfinished.value = strip_ansi(self._serial.unfinished)

    def _menu_chosen(self, label: str) -> None:
        if label == "Clear":
            self._serial.clear()
            self._curves.clear()
            self._draw()
        self.w._consoles.menu_choice(self.w.bo_lines, self.log, label)
