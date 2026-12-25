"""Running a command on another machine with the user's own `ssh`. The host may come from an agent or a file: it is
checked, options are closed with `--`, and what a remote shell reads is quoted. Nothing ever asks for a password."""

from __future__ import annotations

import re
import shlex
import subprocess
from collections.abc import Collection
from pathlib import Path

from candide.core import programs

LOST = 255  # how ssh ends when it is the connection that failed
_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
_HOST = re.compile(rf"(?:{_NAME}@)?{_NAME}")
_FOLDER = re.compile(r"(?:/|~/|~$)[^\x00-\x1f\x7f-\x9f\u2028\u2029\\]*")
_SECONDS = 120.0
_LONGEST_REASON = 300
_OPTIONS = (
    "-T", "-a", "-x",
    *("-o", "BatchMode=yes"),
    *("-o", "ConnectTimeout=10"),
    *("-o", "ServerAliveInterval=15"),
    *("-o", "ServerAliveCountMax=3"),
    *("-o", "ClearAllForwardings=yes"),
)


class SshError(RuntimeError):
    """Why nothing was done there, in words for the user."""


def checked_host(host: str) -> str:
    if not _HOST.fullmatch(host):
        raise ValueError(f"not a machine's name: {host!r}")
    return host


def checked_folder(folder: str) -> str:
    if not _FOLDER.fullmatch(folder):
        raise ValueError(f"not a folder's full path: {folder!r} (it begins with / or ~/)")
    return folder


def program(outside: Collection[Path]) -> str:
    """Never one that a project of `outside` brought."""
    found = programs.find("ssh", outside=outside)
    if found is None:
        raise SshError("ssh is not installed")
    return found


def argv(ssh: str, host: str, script: str, *arguments: str) -> list[str]:
    """Runs `script`, for sh and on one line, whatever shell the user has there; `arguments` are its $1, $2..."""
    return [ssh, *_OPTIONS, "--", checked_host(host), " ".join(["exec sh -c", shlex.quote(script), "candide", *map(shlex.quote, arguments)])]


def for_git(ssh: str) -> dict[str, str]:
    """The environment that makes git use it, whatever the repository's configuration says."""
    return {"GIT_SSH_COMMAND": shlex.join([Path(ssh).as_posix(), *_OPTIONS]), "GIT_SSH_VARIANT": "ssh"}


def run(ssh: str, host: str, script: str, *arguments: str, given: bytes = b"") -> str:
    """What the script printed; SshError when it failed. `given` is what it reads."""
    try:
        done = subprocess.run(argv(ssh, host, script, *arguments), input=given, capture_output=True, timeout=_SECONDS)
    except subprocess.TimeoutExpired:
        raise SshError(f"{host} did not answer in {_SECONDS:.0f} seconds") from None
    except OSError as error:
        raise SshError(str(error)) from error
    if done.returncode != 0:
        raise SshError(reason(host, done.returncode, done.stderr.decode("utf-8", "replace").splitlines()))
    return done.stdout.decode("utf-8", "replace")


def reason(host: str, code: int, said: list[str]) -> str:
    """Why it failed, from what ssh or the command wrote."""
    text = "\n".join(said)
    if "Host key verification failed" in text:
        return f"{host} is not known to this computer yet: connect to it once in a terminal, with `ssh {host}`"
    if code == LOST and "Permission denied" in text:
        return f"{host} refused the login: Candide cannot type a password, so `ssh {host}` has to work without one (a key, ssh-agent)"
    last = last_line(text) or f"ended with code {code}"
    return f"{host} cannot be reached: {last}" if code == LOST else f"on {host}: {last}"


def last_line(text: str) -> str:
    """The last one with something on it, as it can be shown."""
    lines = [line for each in text.splitlines() if (line := "".join(filter(str.isprintable, each)).strip())]
    return lines[-1][:_LONGEST_REASON] if lines else ""
