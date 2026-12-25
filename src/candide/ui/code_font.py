"""The user's font for code, on the screen while the app runs."""

from __future__ import annotations

import contextlib
import threading

import prism


class CodeFont:
    """Of one run of the app, which starts with Candide's own: what the user's lacks (icons) comes from that one."""

    def __init__(self):
        self._family = ""
        self._setting = threading.Lock()

    def show(self, family: str) -> None:
        """From any thread; "" is Candide's own, also shown when this machine has no `family`."""
        if family != self._family:
            self._family = family
            threading.Thread(target=self._set, args=(family,), name="candide-font", daemon=True).start()

    def _set(self, family: str) -> None:
        """On a thread: a machine may have thousands of fonts."""
        file = prism.mono_fonts().get(family, "") if family else ""
        with self._setting, contextlib.suppress(ValueError, RuntimeError):  # it is no font after all; the app has ended
            if family == self._family:
                prism.set_mono_font(str(file))
