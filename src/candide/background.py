"""`candide --background FOLDER`: a project at work with no window until one is asked for
(docs/superpowers/specs/2026-12-23-manager-window-design.md, part 2)."""

from __future__ import annotations

import contextlib
import os
import pathlib
import signal
import socket
import sys
import threading
from collections.abc import Callable, Iterator

from candide.agents.door import Door
from candide.agents.project_agent import ProjectAgent
from candide.agents.project_calls import project_calls
from candide.core.core import Core, open_workspace
from candide.core.registry import Claim, Taken, claim
from candide.core.trust import Trust
from candide.ui.project_host import ProjectHost

TAKEN, REFUSED = 1, 2


def run(folder: pathlib.Path) -> int:
    """Holds the main thread until the project is stopped. The process's exit code."""
    folder = folder.resolve()
    if not Trust().trusts(folder):
        return _refuse(f"{folder} is not trusted: open it once in Candide, and trust it there", REFUSED)
    try:
        held = claim(folder, background=True)
    except Taken as taken:
        return _refuse(str(taken), TAKEN)
    try:
        core = open_workspace(folder)
        if core.agents is None:
            core.close()
            return _refuse(f"no agent can work in {folder}", REFUSED)
        _work(core, held)
    finally:
        held.release()
    return 0


def _refuse(why: str, code: int) -> int:
    print(why, file=sys.stderr, flush=True)
    return code


def _work(core: Core, held: Claim) -> None:
    host = ProjectHost(core)  # first: an agent learns the window's commands when it starts
    calls = project_calls(core, core.agents, ProjectAgent(core.agents))
    door = Door({**calls, **_window_calls(core, host)}, core.agents)
    try:
        held.announce(door.address, door.key)
        with _signals(host.quit):
            host.run()
    finally:
        door.close()


def _window_calls(core: Core, host: ProjectHost) -> dict[str, Callable]:
    root = core.workspace.root

    def show(file: str | None = None) -> None:
        if file is not None and not pathlib.Path(file).resolve().is_relative_to(root):
            raise ValueError(f"{file} is not in {root}")
        host.show(pathlib.Path(file).resolve() if file is not None else None)

    def quit(ask: bool = True) -> bool:
        """False when its window asks the user first: something would be lost."""
        return host.quit(ask=ask)

    return {"show": show, "quit": quit, "unsaved": host.unsaved}


def _leave_terminal() -> None:
    """It is gone: what is printed from now on would fail."""
    nowhere = os.open(os.devnull, os.O_RDWR)
    for descriptor in (0, 1, 2):
        os.dup2(nowhere, descriptor)
    os.close(nowhere)


@contextlib.contextmanager
def _signals(call: Callable[[], object]) -> Iterator[None]:
    """`call` on SIGTERM or Ctrl+C; the end of its terminal does not end the project. A Python handler alone would wait for the main thread, which is
    in the window's own loop: the wake-up socket is written to at once."""
    heard, told = socket.socketpair()
    told.setblocking(False)
    asked = [signal.SIGINT, signal.SIGTERM]
    hangup = getattr(signal, "SIGHUP", None)  # Windows has none
    handled = [each for each in (*asked, hangup) if each is not None]
    before = {each: signal.signal(each, lambda *_: None) for each in handled}
    wakeup = signal.set_wakeup_fd(told.fileno(), warn_on_full_buffer=False)

    def listen() -> None:
        while numbers := heard.recv(16):
            if hangup in numbers:
                _leave_terminal()
            if any(number in asked for number in numbers):
                call()

    listening = threading.Thread(target=listen, name="candide-signals", daemon=True)
    listening.start()
    try:
        yield
    finally:
        signal.set_wakeup_fd(wakeup)
        for each, handler in before.items():
            signal.signal(each, handler)
        told.close()  # ends the thread
        listening.join(1)
        heard.close()
