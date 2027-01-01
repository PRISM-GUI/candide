"""A project that lives without a window: windows open and close on it, one after the other, while its
agents, builds and tests go on (docs/superpowers/specs/2026-12-23-manager-window-design.md)."""

from __future__ import annotations

import logging
import pathlib
import threading

import prism

from candide.app import build_window
from candide.core.core import Core
from candide.ui import mac_dock, window_place
from candide.ui.window_commands import register_window_commands

_LOGGER = logging.getLogger(__name__)


class ProjectHost:
    """`run` holds the main thread, where every system wants its windows."""

    def __init__(self, core: Core):
        self._core = core
        register_window_commands(core)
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
        """Any thread: a window on the project, at `file`; the one there is, in front, when one is open."""
        with self._changed:
            if self._quitting:
                raise RuntimeError("the project is stopping")
            self._asked.append(file)
            if self._window is not None:  # one that closes just now leaves it to the next
                self._window._post(self._take)
                prism.raise_window()
            self._changed.notify_all()

    def unsaved(self) -> list[str]:
        """The files with edits only the window has."""
        window = self._window
        return sorted(window.unsaved_files()) if window is not None else []

    def quit(self, ask: bool = False) -> bool:
        """Any thread but the window's own: ends the window, if any, then the project. With `ask`, a
        window that would lose something shows its question instead, and the answer is False; RuntimeError when it is too busy to tell."""
        window = self._window
        if ask and window is not None and not window.may_stop():
            prism.raise_window()
            return False
        with self._changed:
            self._quitting = True
            if self._window is not None:
                self._window._post(prism.quit)
            self._changed.notify_all()
        return True

    def _next_asked(self) -> bool:
        with self._changed:
            self._changed.wait_for(lambda: self._asked or self._quitting)
            return not self._quitting

    def _run_window(self) -> None:
        with self._changed:
            asked, self._asked = self._asked, []
        window = build_window(self._core)
        window.goes_on(self.quit)
        try:
            with self._changed:
                self._window = window
                self._asked = [*asked, *self._asked]
                window._post(self._take)
                if self._quitting:
                    window._post(prism.quit)
            prism.on_close_request(window.may_close)
            prism.on_file_drop(window.files_dropped)
            mac_dock.enter()
            prism.run(window, title=f"Candide - {self._core.workspace.root.name}", **window_place.of_project())
        finally:
            with self._changed:
                self._window = None
            prism.on_close_request(None)
            prism.on_file_drop(None)
            mac_dock.leave()  # first: what follows may take a moment
            window.close(leave=True)

    def _take(self) -> None:
        """The window's logic thread: it shows what was asked for. One that is ending leaves it to the next."""
        with self._changed:
            window = self._window
            if window is None or window.is_ending:
                return
            asked, self._asked = self._asked, []
        for file in asked:
            if file is not None:
                window._open(str(file))
