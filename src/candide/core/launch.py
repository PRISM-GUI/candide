"""How Candide starts other Candides."""

from __future__ import annotations

import ctypes
import functools
import os
import pathlib
import subprocess
import sys


def candide_command(*args: object) -> list[str]:
    """How to run `candide args…` as a new process: a folder to open, say. Inside an AppImage, the AppImage itself:
    the python running now lives in its mount, which goes away when this window closes."""
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return [appimage, *map(str, args)]
    return [sys.executable, "-P", "-m", "candide", *map(str, args)]  # -P: no module from the folder it starts in


def become(target: pathlib.Path | str, note: str = "") -> None:
    """Another Candide takes the place of this one, which has nothing left to do. `note`: what its window says in its
    status bar, once it opens."""
    command = candide_command(target, *(["--note", note] if note else []))
    if os.name == "nt":  # its `execv` is a new process too, and cuts a folder's name at its spaces
        subprocess.Popen(command)
    else:
        os.execv(command[0], command)


def background_command(folder: pathlib.Path) -> list[str]:
    return candide_command(folder, "--background")


def detached() -> dict:
    """For `Popen`: a process that outlives this one, its terminal, and a Ctrl+C there."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def hide_consoles() -> None:
    """On Windows, a program for the command line (git, a compiler) started by one that has no console gets a console
    of its own: a black window that opens above Candide and takes its keys. From here on, whoever starts one here (a
    library too, hence `Popen` itself), its console has no window. From a terminal nothing changes: they share its."""
    if os.name != "nt" or ctypes.windll.kernel32.GetConsoleWindow():
        return
    sys.executable, sys._base_executable = map(_with_a_console, (sys.executable, sys._base_executable))
    start, asked_for = subprocess.Popen.__init__, subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS

    @functools.wraps(start)
    def without_a_window(self, *args, creationflags: int = 0, **named) -> None:
        hidden = 0 if creationflags & asked_for else subprocess.CREATE_NO_WINDOW
        start(self, *args, creationflags=creationflags | hidden, **named)

    subprocess.Popen.__init__ = without_a_window


def _with_a_console(python: str) -> str:
    """The python beside pythonw.exe, which has no console to share: what a helper starts (Meson its compilers) would
    get a window each."""
    beside = pathlib.Path(python).with_name("python.exe")
    return str(beside) if pathlib.Path(python).name.lower() == "pythonw.exe" and beside.is_file() else python
