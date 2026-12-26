"""The commands the user keeps for a project (build the manual, start a server), each a line for their shell under a name."""

from __future__ import annotations

import os
import pathlib
import re
import shlex
from dataclasses import dataclass

from candide.core import shells
from candide.core.kept_by_name import KeptByName

_PLACE = re.compile(r"""(?P<quote>["']?)\{(?P<of>file|project)\}(?P=quote)""")  # its own quotes are put, not those typed around it


class OwnCommandError(ValueError):
    """The message says what is wrong in what was typed."""


@dataclass(frozen=True)
class OwnCommand:
    line: str  # as typed; `{file}` stands for the shown file and `{project}` for the project's folder
    folder: str = ""  # from the project's
    terminal: bool = False  # in the Terminal panel, where it can be answered

    def argv(self, chosen_shell: str, root: pathlib.Path, shown: str | None) -> list[str]:
        shell = _shell(chosen_shell, root)
        return [shell, "-c", _placed(self.line, root, shown, _quotes_of(shell))]

    def cwd(self, root: pathlib.Path) -> pathlib.Path:
        folder = root / pathlib.Path(self.folder.strip()).expanduser()
        if not folder.is_dir():
            raise OwnCommandError(f"There is no folder {self.folder.strip()}")
        return folder


def kept_commands(file: pathlib.Path | None = None) -> KeptByName[OwnCommand]:
    return KeptByName(file, _read)


def _read(entry: dict) -> OwnCommand | None:
    line, folder = entry.get("line"), entry.get("folder")
    if not isinstance(line, str) or not line or "\n" in line or "\0" in line:  # else a part of it would not be seen
        return None
    return OwnCommand(line, folder if isinstance(folder, str) else "", entry.get("terminal") is True)


def _shell(chosen: str, root: pathlib.Path) -> str:
    shell = shells.command(chosen, root)[0]
    if shells.name_of(shell).lower() == "cmd":  # its quotes are not those a program is started with
        shell = shells.command("powershell", root)[0]
    return shell


def _quotes_of(shell: str):
    if shells.name_of(shell).lower() in ("pwsh", "powershell"):
        return lambda path: "'" + path.replace("'", "''") + "'"
    return shlex.quote


def _placed(line: str, root: pathlib.Path, shown: str | None, quoted) -> str:
    places = {"project": str(root), "file": None if shown is None else os.path.join(root, shown)}

    def place(found: re.Match) -> str:
        if (path := places[found["of"]]) is None:
            raise OwnCommandError("Open a file: {file} stands for the shown one")
        return quoted(path)

    return _PLACE.sub(place, line)
