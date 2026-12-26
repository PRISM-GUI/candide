"""Debug > Open a Crash: the project's programs that crashed, and a core file from anywhere."""

from __future__ import annotations

import prism

from candide.core.crashes import Crash, label
from candide.core.workspace import is_network_path

_ANY_FILE = "Choose a core file\u2026"


def show_crashes(w) -> None:
    """`w`: the window."""
    asked = w._installer.submit(w.core.commands.run, "debug.crashes")
    asked.add_done_callback(lambda done: w._post(lambda: _choose(w, [] if done.exception() else done.result())))


def _choose(w, found: list[Crash]) -> None:
    rows = {**{label(crash): crash for crash in reversed(found)}, _ANY_FILE: None}
    listed = [name for name in reversed(rows) if name != _ANY_FILE] + [_ANY_FILE]
    title = "Look into which crash?" if found else "No crash of this project's programs was kept"
    w._choose(listed, lambda name: _open(w, rows[name]) if rows[name] else _from_a_file(w), title)


def _open(w, crash: Crash) -> None:
    w._debug.start(w.core.languages.get("cpp"), "debug.crash", {"pid": crash.pid} if crash.pid else {"path": crash.path})


def _from_a_file(w) -> None:
    def chosen(paths, error) -> None:
        if error:
            w.status.value = f"Cannot choose a file: {error}"
        elif paths and is_network_path(paths[0]):
            w.status.value = "That file is on another computer"
        elif paths:
            w._debug.start(w.core.languages.get("cpp"), "debug.crash", {"path": paths[0]})

    prism.choose_files(chosen, kind="open", title="The core file of a program that crashed")
