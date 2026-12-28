"""The other processes of a profiled Python program: candide/sampler.py notes each in a file of its own, in one folder."""

from __future__ import annotations

import pathlib
import re

from candide.core.files import read_regular
from candide.core import hot_lines
from candide.core.profiles import MOST_BYTES

FOLDER = "CANDIDE_PROFILE_PROCESSES"  # the variable that names it, for the sampler
_MOST = 500
_STARTS = re.compile(r"_bootstrap \(.*[\\/]multiprocessing[\\/]process\.py:\d+\)$")
_HELPS = re.compile(r"[\\/]multiprocessing[\\/](?:resource_tracker|forkserver)\.py:\d+\)$")


def with_processes(text: str, folder: pathlib.Path) -> tuple[str, str]:
    """The folded `text` of the program with that of the processes it started, under one name; and what is to be said."""
    files = sorted(folder.glob("*.folded"), key=_size, reverse=True)
    of_code: list[str] = []  # the lines of code each says
    found, left_out, room = [], len(files[_MOST:]), MOST_BYTES
    for path in files[:_MOST]:
        try:
            data = read_regular(path, room, allow_symlink=False)
        except OSError:
            left_out += 1
            continue
        room -= len(data)
        stacks, lines = hot_lines.split(data.decode("utf-8", "replace"))
        if work := _work(stacks):
            found.append(work)
            of_code += lines.splitlines()
    if not found and not left_out:
        return text, ""
    name = "1 process it started" if len(found) == 1 else f"{len(found)} processes it started"
    lines = [f"{name if thread == 'MainThread' else f'{thread}, in {name}'};{rest}" for work in found for thread, rest in work]
    said = [f"with {name}, whose times add up" if found else "", f"{left_out} processes more are not counted" if left_out else ""]
    return "\n".join([text.rstrip("\n"), *lines, *of_code]), "; ".join(filter(None, said))


def _size(path: pathlib.Path) -> int:
    try:
        return path.lstat().st_size
    except OSError:
        return 0


def _work(text: str) -> list[tuple[str, str]]:
    """Its lines, by thread, from what the process was given to do; not how multiprocessing starts one, and nothing of its helpers."""
    kept, given, helps = [], False, False
    for line in text.splitlines():
        stack, blank, amount = line.rpartition(" ")
        thread, *frames = stack.split(";")
        begins = next((at for at in range(len(frames), 0, -1) if _STARTS.search(frames[at - 1])), 0)
        given = given or begins > 0
        if not begins and any(map(_HELPS.search, frames)):
            helps = True
        elif frames[begins:]:
            kept.append((thread, ";".join(frames[begins:]) + blank + amount))
    return kept if given or not helps else []
