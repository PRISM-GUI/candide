"""Debugging a Zephyr program in the emulator of its board: QEMU as the build starts it, but held by gdb, by a pipe rather than a port of
this computer, and with the console among what the debugger says."""

from __future__ import annotations

import pathlib
import re
import shlex
import subprocess
from collections.abc import Collection

from candide.core.programs import find

_STARTS = re.compile(r"^\s*COMMAND = cd .+? && (.*)$", re.MULTILINE)
_GDB = re.compile(r"^CMAKE_GDB:\w+=(.+)$", re.MULTILINE)
_LEFT_OUT = ("-pidfile", "-mon")  # each with the word after it: what is for the one who starts it in a terminal
_CONSOLE = "/dev/fd/3"
# gdb shows what its server says on its error output, and gives it a socket for that, which QEMU cannot open as a file: a pipe
# between them. The program waits when nobody reads.
_TO_GDB = '{ "$@" 3>&1 1>&4 4>&- | cat >&2; } 4>&1'
_OTHER_GDBS = ("arm-none-eabi-gdb", "gdb-multiarch", "gdb")
_ASK_SECONDS = 20


def argv(ninja: str) -> list[str] | None:
    """What gdb starts, from the text of a build folder's `build.ninja`; None when it starts no QEMU that waits for gdb."""
    for line in _STARTS.findall(ninja):
        if " -gdb " in line and (words := _words(line)) is not None:
            return ["sh", "-c", _TO_GDB, "sh", *words]
    return None


def _words(line: str) -> list[str] | None:
    try:
        said = shlex.split(line.replace("$$", "$").rpartition(" && ")[2])
    except ValueError:
        return None
    if not said or "-S" not in said or not pathlib.PurePath(said[0]).name.startswith("qemu-system-"):
        return None
    given: list[str] = []
    words = iter(said)
    for word in words:
        if word in _LEFT_OUT:
            next(words, None)
        elif word == "-gdb":
            next(words, None)
            given += [word, "stdio"]
        else:
            given.append(_with_the_console(word))
    return [*given, "-monitor", "none"]


def _with_the_console(word: str) -> str:
    if word.startswith("stdio,id="):
        return f"file,id={word.split(',')[1].removeprefix('id=')},path={_CONSOLE}"
    return word.replace(",sleep=off", ",sleep=on")  # else its clock runs a thousand times too fast


def gdb(cache: str, program: pathlib.Path, outside: Collection[pathlib.Path]) -> str | None:
    """The one of the toolchain the build uses, else one that is installed: the first that can read `program` and speaks to an editor."""
    own = _GDB.search(cache)
    named = [own[1].strip()] if own and not any(pathlib.Path(own[1].strip()).is_relative_to(folder) for folder in outside) else []
    candidates = [*named, *filter(None, (find(name, outside=outside) for name in _OTHER_GDBS))]
    return next((each for each in candidates if _reads(each, program)), None)


def _reads(gdb: str, program: pathlib.Path) -> bool:
    asked = [gdb, "-nx", "-batch", "-ex", "python import gdb.dap; print('candide: yes')", str(program)]
    try:
        said = subprocess.run(asked, stdin=subprocess.DEVNULL, capture_output=True, timeout=_ASK_SECONDS, cwd=pathlib.Path.home())
    except (OSError, subprocess.TimeoutExpired):
        return False
    return b"candide: yes" in said.stdout and b"not in executable format" not in said.stderr
