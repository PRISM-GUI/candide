"""Herdr's core (https://github.com/herdrdev/herdr-core), through its `hc` program: terminals that stay alive on
this computer and on others. One JSON-RPC message a line; `hc connect` carries them on every system.
No command here is for agents: whoever drives `hc` runs commands on all the user's machines."""

from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import shlex
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass

from candide.core.agents import load_agents

_LOGGER = logging.getLogger(__name__)
_CALL_SECONDS = 20.0
_SETTLE_SECONDS = 0.15  # events come in bursts
_AGAIN_SECONDS = 3.0
_QUIET = ("size", "foreground", "doc")  # changes the list does not show
HERE = ""  # this computer, among the machines
_INTERPRETER = re.compile(r"(node|nodejs|bun|deno|python[\d.]*)")  # its script says what runs
_RUNS_ANYTHING = re.compile(r"\w*sh|env|sudo|ssh|tmux|cmd|uvx?|npx")  # a template's program that names no agent


class HerdrError(Exception):
    """What `hc` answered, or why it did not."""


@dataclass(frozen=True)
class Terminal:
    address: str  # "t7", "box/t7"
    title: str
    folder: str
    status: str = ""  # the program's own word: working, blocked, done, error, idle; "" when it says nothing
    message: str = ""
    program: str = ""  # what runs in front there; "" when Herdr does not tell
    argv: tuple[str, ...] = ()  # its command line

    @property
    def machine(self) -> str:
        return self.address.rpartition("/")[0]

    def is_agent(self, known: Collection[str]) -> bool:
        """It says what it does, and what runs in front is one of `known`: the word of an agent that has left may still
        show, and a shell would run a prompt's lines."""
        return bool(self.status) and _agent_name(self.argv, self.program) in known


@dataclass(frozen=True)
class Machine:
    name: str
    state: str  # connected, connecting, needs_login, unreachable...
    why: str = ""


@dataclass(frozen=True)
class Snapshot:
    machines: tuple[Machine, ...] = ()
    terminals: tuple[Terminal, ...] = ()


def program() -> str | None:
    return shutil.which("hc") if shutil.which("herdr-core") else None  # other programs are called hc too


def is_running() -> bool:
    """Whether a core listens already; False on Windows, whose pipe is not looked for. Asking `hc` would start one."""
    return any(_answers(path) for path in _sockets())


def _sockets() -> list[pathlib.Path]:
    if hasattr(os, "getuid"):
        session = os.environ.get("HC_SESSION") or "default"
        state = pathlib.Path(os.environ.get("XDG_STATE_HOME") or pathlib.Path.home() / ".local/state")
        runtimes = filter(None, [os.environ.get("XDG_RUNTIME_DIR"), f"/run/user/{os.getuid()}"])
        folders = [*(pathlib.Path(runtime) / "herdr-core" for runtime in runtimes), state / "herdr-core" / session]
        own = os.environ.get("HC_SOCKET")
        return [pathlib.Path(own)] if own else [folder / f"{session}.sock" for folder in folders]
    return []


def _answers(path: pathlib.Path) -> bool:
    try:
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1.0)
            probe.connect(str(path))
        return True
    except OSError:
        return False


def call(method: str, **params) -> dict:
    """One request; starts the core when none runs. Raises HerdrError."""
    hc = program()
    if hc is None:
        raise HerdrError("Herdr (hc) is not installed")
    request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n"
    process = _connect(hc)
    killer = threading.Timer(_CALL_SECONDS, process.kill)
    killer.start()
    try:
        process.stdin.write(request)
        process.stdin.flush()
        for line in process.stdout:
            answer = _message(line)
            if answer.get("id") == 1:
                return _result(answer)
    except OSError as error:
        raise HerdrError(f"Herdr does not answer: {error}") from error
    finally:
        killer.cancel()
        _end(process)
    raise HerdrError("Herdr did not answer")


def snapshot() -> Snapshot:
    machines = tuple(
        Machine(str(each["name"]), str(each.get("state", "")), str(each.get("why") or ""))
        for each in call("machine.list").get("machines", [])
    )
    terminals = tuple(_terminal(each) for each in call("terminal.list").get("terminals", []))
    return Snapshot(machines, terminals)


def start(argv: list[str], machine: str = HERE, folder: str = "") -> str:
    """Runs `argv` (none: a shell) in a new terminal; its address."""
    where = {"on": machine} if machine else {}
    where |= {"cwd": folder} if folder else {}
    return str(call("terminal.run", argv=argv, no_parent=True, **where)["address"])


def prompt(address: str, text: str) -> bool:
    """Gives something to do to the agent in a terminal; False when it did not begin. Raises HerdrError, also when the
    agent waits for an answer: Herdr's own call refuses then too, so no text of ours can answer a question."""
    text, known = _typed(text), known_agents()
    agent = _terminal(call("terminal.get", terminal=address))  # last thing before sending: Herdr has no call for both
    if not agent.is_agent(known):
        raise HerdrError(f"nothing was sent: what runs in {address} ({agent.program or 'not known'}) is not an agent Candide knows")
    if agent.status == "blocked":
        raise HerdrError(f"{agent.title} ({address}) waits for your answer: give it in its terminal first")
    unchanged = {"if": agent.status} if agent.status in ("idle", "working") else {}  # the words Herdr can compare
    return call("terminal.send", terminal=address, text=text, **unchanged).get("started") is not False


def templates() -> list[str]:
    """The agents the user described for Herdr (~/.config/herdr-core/templates)."""
    return [str(each["name"]) for each in _templates()]


def _templates() -> list[dict]:
    return [each for each in call("templates.list").get("templates", []) if not each.get("error")]


def own_agents() -> frozenset[str]:
    return frozenset(spec.name for spec in load_agents())


def known_agents() -> frozenset[str]:
    """The programs that can be given a prompt: Candide's own agents, and those of the user's templates."""
    programs = {_name(command[0]) for each in _templates() if (command := _words(str(each.get("command", ""))))}
    return own_agents() | {name for name in programs if not _INTERPRETER.fullmatch(name) and not _RUNS_ANYTHING.fullmatch(name)}


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return []


def _agent_name(argv: tuple[str, ...], program: str) -> str:
    """What an interpreter runs, by its command line; else the program. "" when that is not told."""
    name = _name(program)
    if not _INTERPRETER.fullmatch(name):
        return name
    return _name(argv[1]) if len(argv) > 1 and not argv[1].startswith("-") else ""


def _name(path: str) -> str:
    name = path.replace("\\", "/").rpartition("/")[2].lower()
    return name if _INTERPRETER.fullmatch(name) else re.sub(r"\.(exe|cmd|js|mjs|cjs|py)$", "", name)


# Only sh reads the command: fish and csh understand quotes in their own way. csh takes no -l with -c.
_IN_LOGIN_SHELL = """CANDIDE_RUN=$1; export CANDIDE_RUN
case "${SHELL:=/bin/sh}" in
*csh) exec "$SHELL" -c 'exec sh -c $CANDIDE_RUN:q';;
*) exec "$SHELL" -l -c 'exec sh -c "$CANDIDE_RUN"';;
esac"""


def in_login_shell(argv: list[str]) -> list[str]:
    """Over ssh a program gets a bare PATH: the user's own shell knows where the agents are."""
    return ["sh", "-c", _IN_LOGIN_SHELL, "sh", f"unset CANDIDE_RUN; exec {shlex.join(argv)}"]


class Follower:
    """Calls `on_change(snapshot)` from its thread, at first and after each change, until closed.
    `on_change(None)`: the core is gone; it is looked for again, and never started, meanwhile."""

    def __init__(self, on_change: Callable[[Snapshot | None], None]):
        self._on_change = on_change
        self._closed = threading.Event()
        self._changed = threading.Event()
        self._gone = False  # on_change(None) was the last word
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._threads = [
            threading.Thread(target=target, name="candide-herdr", daemon=True) for target in (self._listen, self._tell)
        ]
        for thread in self._threads:
            thread.start()

    def close(self) -> None:
        self._closed.set()
        self._changed.set()
        with self._lock:
            if self._process is not None:
                self._process.kill()
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(_AGAIN_SECONDS)

    def _listen(self) -> None:
        first = True
        while not self._closed.is_set():
            if first or os.name == "nt" or is_running():
                self._events()
                if not self._closed.is_set():
                    self._gone = True
                    self._on_change(None)
            first = False
            self._closed.wait(_AGAIN_SECONDS)

    def _events(self) -> None:
        hc = program()
        if hc is None:
            return
        try:
            with self._lock:
                if self._closed.is_set():
                    return
                process = self._process = _connect(hc)
            process.stdin.write('{"jsonrpc": "2.0", "id": 1, "method": "events.subscribe", "params": {}}\n')
            process.stdin.flush()
            for line in process.stdout:
                message = _message(line)
                if message.get("id") == 1 or message.get("method") == "missed" or _matters(message):
                    self._changed.set()
        except OSError as error:
            _LOGGER.warning("Herdr's events ended: %s", error)
        finally:
            if self._process is not None:
                _end(self._process)

    def _tell(self) -> None:
        last = None
        while self._changed.wait() and not self._closed.is_set():
            time.sleep(_SETTLE_SECONDS)
            self._changed.clear()
            try:
                now = snapshot()
                if now != last or self._gone:
                    self._gone, last = False, now
                    self._on_change(now)
                if any(machine.state == "connecting" for machine in now.machines) and not self._closed.wait(1.0):
                    self._changed.set()
            except (HerdrError, KeyError, TypeError) as error:
                _LOGGER.warning("cannot read Herdr's terminals: %s", error)


def _matters(message: dict) -> bool:
    if message.get("method") == "heartbeat":  # every 15 s: no event tells of a machine that came or went
        return True
    params = message.get("params")
    return message.get("method") == "event" and isinstance(params, dict) and params.get("type") not in _QUIET


def _connect(hc: str) -> subprocess.Popen:
    return subprocess.Popen(
        [hc, "connect"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _end(process: subprocess.Popen) -> None:
    """The connection, not the core nor its terminals."""
    process.kill()
    process.wait()
    for stream in (process.stdin, process.stdout):
        try:
            stream.close()
        except OSError:  # what was not sent yet has nowhere to go
            pass


def _message(line: str) -> dict:
    try:
        message = json.loads(line)
    except ValueError:
        return {}
    return message if isinstance(message, dict) else {}


def _result(answer: dict) -> dict:
    if error := answer.get("error"):
        hint = (error.get("data") or {}).get("hint", "")
        raise HerdrError(_plain(": ".join(filter(None, [str(error.get("message", "")), str(hint)]))))
    result = answer.get("result")
    return result if isinstance(result, dict) else {}


def _terminal(said: dict) -> Terminal:
    status = said.get("status") or {}
    front = said.get("foreground") or {}
    running = str(front.get("name") or "")
    began_as = next(iter(said.get("argv") or []), "")
    title = said.get("name") or status.get("title") or said.get("title") or running or began_as or said["address"]
    folder = (said.get("foreground") or {}).get("cwd") or said.get("cwd") or ""
    return Terminal(
        str(said["address"]), _plain(str(title)), _plain(str(folder)),
        _plain(str(status.get("state") or "")), _plain(str(status.get("msg") or "")),
        _plain(running),
        tuple(map(str, front.get("argv") or ())),
    )


def _typed(text: str) -> str:
    """No escape sequence, which could end the paste and press keys: tasks quote logs and strangers."""
    return "".join(c for c in text.replace("\r\n", "\n") if c.isprintable() or c in "\n\t")


def _plain(text: str) -> str:
    """Programs on other machines write these: one line, nothing invisible."""
    return "".join(c if c.isprintable() else " " for c in text).strip()
