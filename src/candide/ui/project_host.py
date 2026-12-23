"""A project that lives without a window: windows open and close on it, one after the other, while its
agents, builds and tests go on (docs/superpowers/specs/2026-12-23-manager-window-design.md)."""

from __future__ import annotations

import logging
import pathlib
import threading

import prism

from candide.app import build_window
from candide.core.core import Core

_LOGGER = logging.getLogger(__name__)


class ProjectHost:
    """`run` holds the main thread, where every system wants its windows."""

    def __init__(self, core: Core):
        self._core = core
        self._changed = threading.Condition()  # around what follows
        self._asked: list[pathlib.Path | None] = []  # shows no window has taken yet, each with its file
        self._quitting = False
        self._window = None

    def run(self) -> None:
        """Shows windows as they are asked for, until `quit`; then closes the core."""
        try:
            while self._next_asked():
                try:
                    self._run_window()
                except Exception:
                    _LOGGER.exception("the window failed; the project goes on")
                    with self._changed:
                        self._asked = []  # else it would try again for ever, without a screen for one
        finally:
            self._core.close()

    def show(self, file: pathlib.Path | None = None) -> None:
        """Any thread: a window on the project, at `file`; the one there is when one is open."""
        with self._changed:
            self._asked.append(file)
            if self._window is not None:  # one that closes just now leaves it to the next
                self._window._post(self._take)
            self._changed.notify_all()

    def quit(self) -> None:
        """Any thread: ends the window, if any, then the project."""
        with self._changed:
            self._quitting = True
            if self._window is not None:
                self._window._post(prism.quit)
            self._changed.notify_all()

    def _next_asked(self) -> bool:
        with self._changed:
            self._changed.wait_for(lambda: self._asked or self._quitting)
            return not self._quitting

    def _run_window(self) -> None:
        with self._changed:
            asked, self._asked = self._asked, []
        window = build_window(self._core)
        try:
            with self._changed:
                self._window = window
                self._asked = [*asked, *self._asked]
                window._post(self._take)
                if self._quitting:
                    window._post(prism.quit)
            prism.on_close_request(window.may_close)
            prism.run(window, title=f"Candide - {self._core.workspace.root.name}")
        finally:
            with self._changed:
                self._window = None
            prism.on_close_request(None)
            window.close(leave=True)

    def _take(self) -> None:
        """The window's logic thread: it shows what was asked for."""
        with self._changed:
            window, asked, self._asked = self._window, self._asked, []
        for file in asked:
            if file is not None and window is not None:
                window.open_file(str(file))
