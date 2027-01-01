"""The `candide` command: `candide [DIR|FILE]` opens a folder or one file; with neither, a start
window asks for the folder."""

import argparse
import logging
import pathlib
import sys
import threading
import time
import warnings
from collections.abc import Callable
from concurrent.futures import Future, wait

import prism

from candide import __version__
from candide.agents.door import Client, DoorError, Silent
from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.first_start import is_first
from candide.core.recent import RecentFolders
from candide.core.registry import Claim, Taken, claim, open_elsewhere
from candide.core.launch import become, hide_consoles
from candide.core.setup import complete_path
from candide.manager.kept import claim_kept
from candide.ui import window_place
from candide.ui.manager_window import manager_window
from candide.ui.start_window import folder_of, start_window

_LOGGER = logging.getLogger(__name__)
_TURN_SECONDS = 0.0005  # of a thread that computes, before another gets Python's lock. With Python's own 5 ms, a thread that reads files, or the window's,
# waits that long after every read while the background work goes on: a form that reads a project took 5 s and not 0.5 s
_STARTING_SECONDS = 30.0  # a background project that opens its door
_PROMPT_SECONDS = 1.0  # a disk that is well answers sooner
_STOPPING_SECONDS = 15.0  # a project that closes its agents and tools


def main(argv=None):
    hide_consoles()
    complete_path()
    sys.setswitchinterval(_TURN_SECONDS)
    warnings.filterwarnings("ignore", category=SyntaxWarning)  # of the code that is open: Candide reads it often, on several threads
    parser = argparse.ArgumentParser(
        prog="candide", description="A code editor where AI agents are peers."
    )
    parser.add_argument(
        "path",
        type=pathlib.Path,
        nargs="?",
        help="a folder to open, or a file to open in its folder; none: choose one in a start window",
    )
    parser.add_argument(
        "--background", action="store_true", help="the folder's agents at work with no window, until one is asked for"
    )
    parser.add_argument(
        "--note", default="", help="a line to show in the window's status bar, once it opens"
    )
    parser.add_argument("--manager", action="store_true", help="one window to talk to the agents of several projects")
    parser.add_argument("--version", action="version", version=f"candide {__version__}")
    args = parser.parse_args(argv)
    if args.background and (args.path is None or not args.path.is_dir()):
        parser.error("--background needs a folder")
    if args.manager and (args.path is not None or args.background):
        parser.error("--manager goes alone: its projects are chosen in its window")
    if args.manager:
        return _manage()
    if args.path is None:
        return _start()
    target = args.path.resolve()
    if args.background:
        from candide import background

        sys.exit(background.run(target))
    workspace = target if target.is_dir() else target.parent
    initial = None if target.is_dir() else target
    held, said = _claim_or_show(workspace, initial)
    if held is None:
        if not said:
            return _remember(workspace)
        print(said, file=sys.stderr, flush=True)
        return _start(said)
    try:
        reopen = _open(workspace, initial, args.note)
    finally:
        held.release()
    if reopen:
        become(target)


def _claim_or_show(workspace: pathlib.Path, initial: pathlib.Path | None) -> tuple[Claim | None, str]:
    """The folder, for this process; else "" once the background project that has it shows its window, or
    why nothing shows. One that is starting or stopping is waited for."""
    give_up = time.monotonic() + _STOPPING_SECONDS
    starts_until = time.monotonic() + _STARTING_SECONDS
    while True:
        try:
            return claim(workspace), ""
        except Taken as taken:
            entry = taken.entry
        if entry is not None and entry.starting:
            if time.monotonic() > starts_until:
                return None, f"{workspace.name} is starting in the background, but does not finish"
            time.sleep(0.2)
            continue
        if entry is None or not entry.background:
            return None, open_elsewhere(workspace.name)
        try:
            Client(entry).call("show", file=str(initial) if initial is not None else None)
            return None, ""
        except DoorError as error:
            if isinstance(error, Silent) or time.monotonic() > give_up:
                return None, f"{workspace.name} works in the background, but shows no window: {error}"
        time.sleep(0.2)


def _open(workspace: pathlib.Path, initial: pathlib.Path | None, note: str = "") -> bool:
    """The folder's window, until it closes. True when it asks to be opened again. `note`: said in its status bar."""
    first = is_first()
    _remember(workspace)
    core = open_workspace(workspace, opening=True)
    window = build_window(core, initial)
    if note:
        window.status.value = note
    if first:
        window.welcome()
    window.may_reopen = True
    failed = False
    prism.on_close_request(window.may_close)
    prism.on_file_drop(window.files_dropped)
    try:
        prism.run(window, title=f"Candide - {workspace.name}", **window_place.of_project())
    except BaseException:
        failed = True
        raise
    finally:
        prism.on_close_request(None)
        prism.on_file_drop(None)
        try:
            window.close()
        except Exception:
            if not failed:
                raise
            _LOGGER.exception("window close failed after the run error")
    return window.reopening


def _start(said: str = "") -> None:
    """The start window, saying `said`; the folder chosen there replaces this process, as a launcher
    expects one."""
    start = start_window(RecentFolders(), first=is_first())
    if said:
        start.message.value = said
    prism.on_file_drop(start.dropped)
    try:
        prism.run(start, title="Candide", **window_place.of_start())
    finally:
        prism.on_file_drop(None)
        start.close()
    if start.chosen is not None:
        _remember(folder_of(start.chosen))  # what the first start asks was asked here: not again in the project
        become(start.chosen, start.note)
    elif start.wants_manager:
        become("--manager")


def _manage() -> None:
    """The manager's window; one at a time, since it keeps one list and one chat. It opens, and closes, on a home
    whose disk does not answer too."""
    claimed = _aside(claim_kept)
    wait([claimed], _PROMPT_SECONDS)
    failure = claimed.exception() if claimed.done() else None
    if failure is None:
        window = manager_window(lambda: claimed.result()[1])
        try:
            prism.on_close_request(window.may_close)
            prism.on_file_drop(window.files_dropped)
            prism.run(window, title="Candide - Projects", **window_place.MANAGER)  # nothing read from a home that may not answer
        finally:
            prism.on_close_request(None)
            prism.on_file_drop(None)
            window.close()
            if claimed.done() and claimed.exception() is None:
                wait([_aside(claimed.result()[0].release)], _PROMPT_SECONDS)
        failure = window.failure
    if failure is not None:
        said = "The manager is open already" if isinstance(failure, Taken) else f"The manager's list cannot be read: {failure}"
        print(said, file=sys.stderr, flush=True)
        _start(said)


def _aside[T](call: Callable[[], T]) -> Future[T]:
    """On a thread that the end of the process does not wait for."""
    done: Future[T] = Future()

    def run() -> None:
        try:
            done.set_result(call())
        except Exception as error:
            done.set_exception(error)

    threading.Thread(target=run, name="candide-aside", daemon=True).start()
    return done


def _remember(workspace: pathlib.Path) -> None:
    try:
        RecentFolders().add(workspace)
    except OSError:
        _LOGGER.exception("could not record %s as a recent folder", workspace)


if __name__ == "__main__":
    main()
