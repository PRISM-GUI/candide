"""One cell of a script under the debugger. Its kernel compiles each cell under the script's own name, so a breakpoint of the script stops
there, also in a function that another cell made; the debugger waits, and the kernel connects to it."""

from __future__ import annotations

import ast
import textwrap
import threading
from collections.abc import Callable

from candide.core.debugger import DebugState

_LISTENS = 3.0  # seconds


def first_line(text: str) -> int | None:
    """Of what runs in a cell, from its own first line; None when Python alone cannot read it."""
    try:
        body = ast.parse(textwrap.dedent(text)).body
    except (SyntaxError, ValueError):
        return None
    does = [each for each in body if not (isinstance(each, ast.Expr) and isinstance(each.value, ast.Constant))]
    return does[0].lineno - 1 if does else None


class CellDebugging:
    """Held by the scripts' side, one at a time as the debugger is. The window's thread only."""

    def __init__(self, window):
        self.w = window
        self._script = self._run = None
        self._wanted: Callable[[], None] | None = None  # asks for the debugger, once the kernel is ready
        self._leave: Callable[[], object] | None = None  # ends the debugger's session
        self._begun = False  # the cell was given to the kernel
        self._unobserve = window.core.debugger.observe(lambda state: window._post(lambda: self._debugger_said(state)))

    def close(self) -> None:
        self._unobserve()

    def start(self, script, run) -> None:
        self.stop()
        self._forget()  # that session's end is not the next one's
        self._script, self._run = script, run
        self._wanted = lambda: self._ask(script, run)
        script.session.open()  # else its first cell does
        self.kernel_changed(script)

    def kernel_changed(self, script) -> None:
        if script is not self._script:
            return
        session = script.session
        if self._wanted is not None:
            if session.ready and not session.busy:
                wanted, self._wanted = self._wanted, None
                wanted()
            elif not session.alive:
                self._end()
        elif self._begun and self._leave is not None and not session.waits(self._run.cell):
            if session.undebugged:
                self.w.status.value = f"Not debugged: {session.undebugged}"
            self._end()

    def _ask(self, script, run) -> None:
        post = self.w._post
        self.w._debug.debug_kernel(
            f"Debugging {run.piece.name}",
            waits=lambda port: post(lambda: self._connect(run, port)),
            again=lambda: post(lambda: self.start(script, run)),
            stop=lambda: post(self.stop),
            stop_at=self._stop_at(script, run),
            began=lambda leave: self._began(run, leave),
        )

    def _stop_at(self, script, run) -> tuple[str, int] | None:
        """The first line, unless the cell has a breakpoint."""
        piece = run.piece
        if any(each.enabled and piece.first <= line <= piece.last for line, each in self.w.core.breakpoints.items(script.path)):
            return None
        at = first_line(piece.text)
        return None if at is None else (script.path, piece.first + at)

    def _began(self, run, leave: Callable[[], object]) -> None:
        if run is self._run:
            self._leave = leave
            self.kernel_changed(self._script)
        else:
            self.w._runner.submit(leave)

    def _connect(self, run, port: int) -> None:
        if run is self._run:
            self._begun = True
            self._script.session.debug(run.cell, port)

    def stop(self) -> None:
        """The cell too: let go first, it would run on out of sight. A kernel that does not listen is left after a while."""
        script, leave = self._script, self._leave
        if script is None:
            return
        if leave is None:  # it still begins: it is left as soon as it has
            self._forget()
            return
        script.session.interrupt()
        timer = threading.Timer(_LISTENS, leave)
        timer.daemon = True
        timer.start()

    def _debugger_said(self, state: DebugState) -> None:
        if state.status == "ended" and self._leave is not None:
            self._forget()

    def _end(self) -> None:
        if self._leave is not None:
            self.w._runner.submit(self._leave)
        self._forget()

    def _forget(self) -> None:
        self._script = self._run = self._wanted = self._leave = None
        self._begun = False
