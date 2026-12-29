"""How Candide starts other Candides."""

from __future__ import annotations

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


def become(target: pathlib.Path | str) -> None:
    """Another Candide takes the place of this one, which has nothing left to do."""
    command = candide_command(target)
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
