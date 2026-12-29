"""Which debug adapter a language uses: the first one of its `[[debuggers]]` that is there."""

from __future__ import annotations

import os
import pathlib
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable

from candide.core import apple_tools, download, npm, rustup, tools
from candide.core.languages import Debugger, Language

_PYTHON, _NODE, _DOWNLOADED = "{python}", "{node}", "{downloaded}"
_LLDB = "lldb-dap"
_HOMEBREWS_LLVM = ("/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin")  # it keeps it off the PATH
SERVER = "{server}"  # where an adapter that is a server is to listen
_NO_SOCKET = "not debugged on Windows yet: other users of this computer could reach the debugger and run programs as you"


def fill(launch, context: dict[str, str]):
    """`launch` with each "{name}" in its strings replaced from `context`; KeyError for a name
    the context lacks."""
    if isinstance(launch, str):
        return launch.format_map(context)
    if isinstance(launch, list):
        return [fill(item, context) for item in launch]
    if isinstance(launch, dict):
        return {key: fill(value, context) for key, value in launch.items()}
    return launch


def resolve(debugger: Debugger) -> list[str] | None:
    """The adapter's command with its program found, or None when it is not installed."""
    if debugger.download:
        entry = _folder(debugger) / debugger.download["program"]
        filled = {_NODE: npm.node(), _DOWNLOADED: str(entry)}
        return [filled.get(word, word) for word in debugger.command] if entry.is_file() else None
    program, *arguments = debugger.command
    if program == _PYTHON:
        python = _python_with_module(debugger.install or "")
        return None if python is None else [python, *arguments]
    found = _program(program)
    if found is None or not _can_start(found) or (debugger.needs and shutil.which(debugger.needs) is None):
        return None
    return [rustup.real(found) if rustup.is_proxy(found) else found, *arguments]


def _program(name: str) -> str | None:
    """On a Mac, Apple's own first: one of another maker on the PATH may not be signed, and is then refused the programs it debugs."""
    if sys.platform != "darwin" or name != _LLDB:
        return shutil.which(name)
    return apple_tools.find(name) or shutil.which(name) or shutil.which(name, path=os.pathsep.join(_HOMEBREWS_LLVM))


def _can_start(program: str) -> bool:
    """Windows starts an .exe, a .bat, a .cmd or a .com: rustup's `rust-gdb` is a shell script there, a file to read."""
    return os.name != "nt" or pathlib.PurePath(program).suffix.lower() in (".exe", ".bat", ".cmd", ".com")


def is_server(command: list[str]) -> bool:
    return any(SERVER in word for word in command)


def cannot_be_reached(command: list[str]) -> str:
    """Why an adapter is not to be started here, "" when it may be: a server needs a socket only the user can open."""
    return _NO_SOCKET if is_server(command) and not hasattr(socket, "AF_UNIX") else ""


def refusal(language: Language) -> str:
    """Why nothing debugs this language here, whatever is installed; "" else."""
    whys = [cannot_be_reached(debugger.command) for debugger in language.debuggers]
    return f"{language.display_name}: {whys[0]}" if whys and all(whys) else ""


def with_views(debugger: Debugger, launch: dict) -> dict:
    """With what shows the types of the language, when its compiler brings it."""
    views = rustup.lldb_views() if debugger.views == "rustc" else []
    return {**launch, "initCommands": [*views, *launch.get("initCommands", [])]} if views else launch


def first_available(language: Language) -> Debugger | None:
    return next((debugger for debugger in language.debuggers if resolve(debugger)), None)


def choices(language: Language) -> list[tuple[str, str]]:
    """The pick list: (label, debugger name) for each debugger of the language."""
    return [(_label(debugger), debugger.name) for debugger in language.debuggers]


def install(debugger: Debugger, installer: Callable[[str], None] | None = None) -> None:
    """Installs the adapter into the tools environment, or beside it; tools.InstallError says why not."""
    if debugger.download:
        _fetch(debugger)
        return
    if debugger.install is None:
        raise tools.InstallError(f"{debugger.name} is a system tool: install it with your package manager")
    (installer or tools.install)(debugger.install)


def _folder(debugger: Debugger) -> pathlib.Path:
    # simplify: its version is not in the name: a copy made by an older Candide is used until it is installed again.
    return tools.tools_dir().parent / debugger.name


def _fetch(debugger: Debugger) -> None:
    said = debugger.download
    try:
        download.install(download.Release(said["url"], said["size"], said["sha256"]), _folder(debugger), said["program"], lambda _said: None)
    except download.DownloadError as error:
        raise tools.InstallError(str(error)) from error


def _label(debugger: Debugger) -> str:
    if resolve(debugger):
        return debugger.name
    note = "not installed: install" if debugger.installable else "not installed"
    return f"{debugger.name} ({note})"


def _python_with_module(module: str) -> str | None:
    """The tools environment's Python when it has the module, else the running one; first wins."""
    candidates = [str(tools.executable("python")), sys.executable]
    return next(
        (python for python in candidates if _exists(python) and _imports(python, module)), None
    )


def _exists(python: str) -> bool:
    return pathlib.Path(python).exists()


def _imports(python: str, module: str) -> bool:
    result = subprocess.run(
        [python, "-P", "-c", f"import {module}"], capture_output=True, check=False, timeout=30
    )
    return result.returncode == 0
