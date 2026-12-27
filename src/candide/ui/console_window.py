"""What programs print: the Build and Run panels. And the Candide Console, a prompt that scripts Candide itself, there once asked for: the
project's own console is in script_results.py."""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import os
import pathlib

from candide.core.build_progress import how_far, how_far_tests
from candide.core.build_system import WITH_TARGETS, build_system
from candide.plugins.meson import WRAPS_CHANNEL
from candide.plugins.pytest_tests import CHANNEL as TESTS_CHANNEL
from candide.plugins.pytest_tests import FIND_CHANNEL
from candide.plugins.run import RUN_CHANNEL
from candide.ui import hints, panel_icons
from candide.ui.clipboard import copy_text
from candide.ui.console import History, code_lines, output_lines
from candide.ui.console_log import ConsoleLog
from candide.ui.context_menus import selected_text

_LOGGER = logging.getLogger(__name__)
SCRIPTING = "scripting"  # the Candide Console's panel
_RUN_CHANNELS = (RUN_CHANNEL, TESTS_CHANNEL)  # shown in the Run panel


class ConsoleSide:
    """Held by the window, `w`: its console_*, build_lines, run_lines and wraps_lines fields."""

    def __init__(self, window):
        self.w = window
        self._kernel = None
        self._history = History()
        # Its own worker: a slow cell must not hold up the palette's commands.
        self._runner = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-console")
        self._run_cwd: pathlib.Path | None = None
        system = build_system(window.core)
        builds = system is not None
        self._hints = {"build": hints.BUILD if builds else hints.OUTPUT, "run": hints.RUN_TARGET if system in WITH_TARGETS else hints.RUN}
        self.build_log = self.log_for(window.build_lines, self._build_bases, window.build_output_menu)
        self.wraps_log = self.log_for(window.wraps_lines, self._build_bases)
        self.run_log = self.log_for(window.run_lines, self.run_bases, window.run_output_menu)
        self.kernel_log = self.log_for(window.console_lines, self._kernel_bases, window.console_menu)
        window.console_input.on_submit(self.submit)
        window.console_input.on_key(self.key)
        panels = window.core.panels
        panels.add("console", "Console", lambda vb: window._scripts.build_console(vb), area="bottom", icon=panel_icons.CONSOLE)
        panels.add(SCRIPTING, "Candide Console", self._build_console, area="bottom", icon=panel_icons.SCRIPTING)
        panels.hold_back(SCRIPTING)
        # Without a build it holds what the tools print: a server's install, a new project's setup.
        panels.add("build", "Build" if builds else "Output", self._output_panel("build", window.build_lines, window.build_output_menu), area="bottom", icon=panel_icons.BUILD)
        if not builds:
            panels.hold_back("build")  # until one of them prints
        panels.add("run", "Run", self._output_panel("run", window.run_lines, window.run_output_menu), area="bottom", icon=panel_icons.RUN)

    def show_scripting(self) -> None:
        self.w._reveal_panel(SCRIPTING)
        self.w.console_input.focus()

    @property
    def kernel_started(self) -> bool:
        return self._kernel is not None

    def log_for(self, document, bases, menu=None) -> ConsoleLog:
        """`document` as a log whose file names open; relative ones are looked for in `bases()`.
        `menu` is its right-click menu."""
        log = ConsoleLog(document, bases, self.w.core.workspace.root)
        document.set_link_click(lambda target: self.w._open_link(target, document.text))
        if menu is not None:
            menu.on_choice(functools.partial(self.menu_choice, document, log))
        return log

    def menu_choice(self, document, log: ConsoleLog, label: str) -> None:
        if label == "Copy":
            copy_text(selected_text(document.text, document.selection))
        elif label == "Copy all":
            copy_text(document.text)
        elif label == "Clear":
            log.clear()

    def output_arrived(self, event) -> None:
        if event.channel == FIND_CHANNEL:
            return
        if event.channel in _RUN_CHANNELS and event.kind == "start":
            self._run_cwd = event.cwd
        self._log_of_channel(event.channel).apply(event)
        counted = {"build": how_far, TESTS_CHANNEL: how_far_tests}.get(event.channel)
        if counted is not None and (said := counted(event.lines)):
            self.w._post(lambda: self.w._say_how_far(said))
        if event.kind != "lines" and event.channel != WRAPS_CHANNEL:
            self.w._post(lambda: self._reveal(event))

    def show_past(self, event) -> None:
        """What was printed before this window opened: shown, without bringing the panel up."""
        if event.channel in _RUN_CHANNELS and event.kind == "start":
            self._run_cwd = event.cwd
        if event.channel != FIND_CHANNEL:
            self._log_of_channel(event.channel).apply(event)
            if event.channel not in _RUN_CHANNELS:
                self.w._post(lambda: self.w.let_in_panel("build"))

    def _log_of_channel(self, channel: str) -> ConsoleLog:
        logs = {RUN_CHANNEL: self.run_log, TESTS_CHANNEL: self.run_log, WRAPS_CHANNEL: self.wraps_log}
        return logs.get(channel, self.build_log)

    def _reveal(self, event) -> None:
        if event.kind == "start":
            self._show_output(event)
        elif event.kind == "finish" and event.channel not in _RUN_CHANNELS:
            self.w._meson.refresh()  # a compile may have reconfigured; a test run has results

    def _show_output(self, event) -> None:
        """The panel in front, unless that folds away the one in use: the Tests panel that started
        the run, an agent's session, the Problems of the build before."""
        layout, name = self.w.layout, "run" if event.channel in _RUN_CHANNELS else "build"
        self.w.let_in_panel(name)
        sides = {entry["name"]: entry["side"] for entry in layout.auto_hidden}
        if event.by_agent:
            gives_way = {"build", "run"}
        elif event.channel == RUN_CHANNEL:  # what a program prints is what it was run for
            gives_way = sides.keys() - {"agents"}
        else:
            gives_way = {other for other, side in sides.items() if side == sides.get(name)} - ({"problems"} if name == "build" else set())
        if name not in sides or layout.auto_open in {"", *gives_way}:
            self.w._reveal_panel(name)

    def _build_bases(self) -> list[pathlib.Path]:
        folder = self.w.core.workspace.active_build
        root = self.w.core.workspace.root
        return [root] if folder is None else [folder.path, root]

    def run_bases(self) -> list[pathlib.Path]:
        root = self.w.core.workspace.root
        return [root] if self._run_cwd is None else [self._run_cwd, root]

    def _kernel_bases(self) -> list[pathlib.Path]:
        return [pathlib.Path(os.getcwd()), self.w.core.workspace.root]

    def _output_panel(self, name: str, document, menu):
        return lambda vb: vb.vstack(
            lambda: (self.w._failures.line(vb, name), vb.log_view(document), vb.when_empty(self._hints[name]), vb.context_menu(menu))
        )

    def _build_console(self, vb):
        vb.vstack(
            lambda: (
                vb.log_view(self.w.console_lines),
                vb.when_empty(hints.SCRIPTING),
                vb.widget(self.w.console_input),
                vb.context_menu(self.w.console_menu),
            )
        )

    def submit(self, code: str) -> None:
        if not code.strip():
            return
        self._history.add(code)
        self.w.console_input.value = ""
        self.kernel_log.reset_colour()
        self.kernel_log.write_rows(code_lines(code))
        self._runner.submit(self._execute, code).add_done_callback(
            lambda future: self.w._post(lambda: self._done(future))
        )

    def _execute(self, code: str):
        if self._kernel is None:
            from candide.kernel import Kernel  # IPython: loaded on the first line run

            self._kernel = Kernel(self.w.core)
            self._kernel.start()
        return self._kernel.execute(code)

    def _done(self, future) -> None:
        try:
            self.kernel_log.write_rows(output_lines(future.result()))
        except Exception as error:
            _LOGGER.exception("the console failed")
            self.kernel_log.write([f"console error: {error}"], tone="error")

    def key(self, key: str) -> bool:
        if key == "Up":
            self.w.console_input.value = self._history.older(self.w.console_input.value)
        elif key == "Down":
            self.w.console_input.value = self._history.newer()
        else:
            return False
        return True

    def close(self) -> None:
        if self._kernel is not None:
            self._kernel.interrupt()  # a cell still running stops before the kernel does
        self._runner.shutdown(wait=True, cancel_futures=True)
        if self._kernel is not None:
            self._kernel.stop()
