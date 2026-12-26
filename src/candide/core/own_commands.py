"""The commands the user keeps for a project (build the manual, start a server), each a line for their shell under a name."""

from __future__ import annotations

import os
import pathlib
import re
from dataclasses import dataclass
from typing import NamedTuple

from candide.core import shells
from candide.core.kept_by_name import KeptByName

_PLACE = re.compile(r"\{(?P<of>file|project)\}")
_VARIABLES = {"file": "CANDIDE_FILE", "project": "CANDIDE_PROJECT"}


class _Style(NamedTuple):
    escape: str
    reference: dict[str, str | None]  # to a variable, by the quote it is in; None: it would not be read there


# In quotes: they end, the variable comes in its own, and they start again.
_POSIX = _Style("\\", {"": '"$%s"', '"': '""$%s""', "'": "'\"$%s\"'"})
_POWERSHELL = _Style("`", {"": '"${env:%s}"', '"': "${env:%s}", "'": None})
_NU = _Style("\\", {"": "$env.%s", '"': None, "'": None})


class OwnCommandError(ValueError):
    """The message says what is wrong in what was typed."""


@dataclass(frozen=True)
class OwnCommand:
    line: str  # as typed; `{file}` stands for the shown file and `{project}` for the project's folder
    folder: str = ""  # from the project's
    terminal: bool = False  # in the Terminal panel, where it can be answered

    def argv(self, chosen_shell: str, root: pathlib.Path) -> list[str]:
        """To be run with `variables`."""
        shell = _shell(chosen_shell, root)
        return [shell, "-c", _placed(self.line, _style_of(shell))]

    def variables(self, root: pathlib.Path, shown: str | None) -> dict[str, str]:
        if shown is None and "{file}" in self.line:
            raise OwnCommandError("Open a file: {file} stands for the shown one")
        return {"CANDIDE_PROJECT": str(root)} | ({} if shown is None else {"CANDIDE_FILE": os.path.join(root, shown)})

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


def _style_of(shell: str) -> _Style:
    name = shells.name_of(shell).lower()
    return _POWERSHELL if name in ("pwsh", "powershell") else _NU if name == "nu" else _POSIX


def _placed(line: str, style: _Style) -> str:
    """The shell reads each path from a variable: whatever a file is named, this shell never reads its name as a part of the line.
    Another that the line starts (`sh -c "cat {file}"`) would: the manual says what to write for it."""
    parts, end = [], 0
    for found in _PLACE.finditer(line):
        before = line[: found.start()]
        if style is _POSIX and "`" in before:
            raise OwnCommandError(f"Write $(\u2026) instead of `\u2026` in a line with {found[0]}")
        reference = style.reference[_quoted_in(before, style.escape)]
        if reference is None:
            raise OwnCommandError(f"This shell does not read {found[0]} within these quotes: put it outside of them")
        parts += [line[end : found.start()], reference % _VARIABLES[found["of"]]]
        end = found.end()
    return "".join([*parts, line[end:]])


def _quoted_in(before: str, escape: str) -> str:
    """The quote that is open after `before`, "" when none is; what is in ( ) has its own."""
    opened, at = [""], 0
    while at < len(before):
        letter, quote = before[at], opened[-1]
        if letter == escape and quote != "'":
            at += 1
        elif letter == quote:
            opened[-1] = ""
        elif letter in "'\"" and not quote:
            opened[-1] = letter
        elif before.startswith("$(", at) and quote != "'":
            opened.append("")
            at += 1
        elif letter == "(" and not quote:
            opened.append("")
        elif letter == ")" and not quote and len(opened) > 1:
            opened.pop()
        at += 1
    return opened[-1]
