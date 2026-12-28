"""What is left of programs that crashed: the core files of the project's folder, and what systemd kept (coredumpctl). A debugger shows from one
where the program was, with its variables."""

from __future__ import annotations

import datetime
import json
import pathlib
import re
import signal
import struct
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass

from candide.core import programs
from candide.core.files import is_own_file

_CORE_NAME = re.compile(r"core|core[.-][\w.%-]*|[\w.-]+\.core|vgcore\.\d+")
_HEAD = 18  # bytes of an ELF file, up to its kind
_ELF, _MACHO = b"\x7fELF", (b"\xcf\xfa\xed\xfe",)
_IS_CORE = 4  # the kind, for both
_PATIENCE = 20.0
_DUMPING = 300.0
_MOST = 50


@dataclass(frozen=True)
class Crash:
    program: str
    when: float  # seconds
    signal: str = ""
    path: str = ""  # of its core file, "" when systemd has it
    pid: int = 0  # by which systemd gives it


def is_core_file(path: pathlib.Path) -> bool:
    try:
        with open(path, "rb") as file:
            head = file.read(_HEAD)
    except OSError:
        return False
    if head[:4] == _ELF and len(head) == _HEAD:
        return struct.unpack("<H" if head[5] == 1 else ">H", head[16:18])[0] == _IS_CORE
    return len(head) >= 16 and head[:4] in _MACHO and struct.unpack("<I", head[12:16])[0] == _IS_CORE


def crashes_of(root: pathlib.Path) -> list[Crash]:
    """Those of the project's programs, the last first."""
    return sorted([*_in_folder(root), *_of_systemd(root)], key=lambda crash: -crash.when)[:_MOST]


def is_of_project(root: pathlib.Path, path: str, pid: int) -> bool:
    return any(crash.pid == pid for crash in _of_systemd(root)) if pid else is_own_file(root, path)


def _in_folder(root: pathlib.Path) -> Iterable[Crash]:
    for path in root.iterdir():
        if _CORE_NAME.fullmatch(path.name) and path.is_file() and is_core_file(path):
            yield Crash(path.name, path.stat().st_mtime, path=str(path))


def _of_systemd(root: pathlib.Path) -> list[Crash]:
    if (program := programs.find("coredumpctl", outside=[root])) is None:
        return []
    try:
        said = subprocess.run([program, "list", "--json=short", "--quiet"], capture_output=True, text=True, timeout=_PATIENCE, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return systemd_crashes(said, root)


def systemd_crashes(said: str, root: pathlib.Path) -> list[Crash]:
    try:
        listed = json.loads(said or "[]")
    except ValueError:
        return []
    found = []
    for one in listed if isinstance(listed, list) else []:
        try:
            if one["corefile"] in ("present", "truncated", "journal") and pathlib.PurePath(one["exe"]).is_relative_to(root):
                found.append(Crash(pathlib.PurePath(one["exe"]).relative_to(root).as_posix(), one["time"] / 1e6, _signal(one["sig"]), pid=int(one["pid"])))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _signal(number: int) -> str:
    try:
        return signal.Signals(number).name
    except ValueError:
        return f"signal {number}"


def core_kept_of(pid: int, folder: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    """The core file systemd kept of a program, in `folder`, which holds one at a time: they are large. OSError when it does not give it."""
    program = programs.find("coredumpctl", outside=[root])
    if program is None:
        raise OSError("coredumpctl is not installed")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / "core"
    path.unlink(missing_ok=True)
    try:
        done = subprocess.run([program, "dump", str(int(pid)), f"--output={path}"], capture_output=True, text=True, timeout=_DUMPING, check=False)
    except subprocess.TimeoutExpired as error:
        raise OSError("coredumpctl did not answer") from error
    if done.returncode != 0 or not path.is_file():
        raise OSError((done.stderr.strip().splitlines() or ["coredumpctl gave nothing"])[-1])
    path.chmod(0o600)
    return path


def label(crash: Crash, now: datetime.datetime | None = None) -> str:
    """"src/app  SIGSEGV, today at 14:03"."""
    now = now or datetime.datetime.now()
    when = datetime.datetime.fromtimestamp(crash.when)
    days = (now.date() - when.date()).days
    day = {0: "today", 1: "yesterday"}.get(days, f"{when.day} {when:%B %Y}" if days > 1 else "today")
    return f"{crash.program}  {f'{crash.signal}, ' if crash.signal else ''}{day} at {when:%H:%M}"
