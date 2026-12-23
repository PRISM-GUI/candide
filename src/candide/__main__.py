"""The `candide` command: `candide [DIR|FILE]` opens a folder or one file; with neither, a start
window asks for the folder."""

import argparse
import logging
import os
import pathlib
import sys

import prism

from candide import __version__
from candide.agents.door import Client, DoorError
from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.recent import RecentFolders
from candide.core.registry import Entry, Taken, claim
from candide.ui.new_project import candide_command
from candide.ui.start_window import start_window

_LOGGER = logging.getLogger(__name__)
_SHOWN = "shown"


def main(argv=None):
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
    parser.add_argument("--version", action="version", version=f"candide {__version__}")
    args = parser.parse_args(argv)
    if args.background and (args.path is None or not args.path.is_dir()):
        parser.error("--background needs a folder")
    if args.path is None:
        return _start()
    target = args.path.resolve()
    if args.background:
        from candide import background

        sys.exit(background.run(target))
    workspace = target if target.is_dir() else target.parent
    initial = None if target.is_dir() else target
    try:
        held = claim(workspace)
    except Taken as taken:
        said = _shown_by(taken.entry, initial) or f"{workspace.name} is open in another Candide window"
        if said == _SHOWN:
            return _remember(workspace)
        print(said, file=sys.stderr, flush=True)
        return _start(said)
    try:
        reopen = _open(workspace, initial)
    finally:
        held.release()
    if reopen:
        _replace_process(target)


def _shown_by(entry: Entry | None, initial: pathlib.Path | None) -> str:
    """Asks a project at work in the background for its window: _SHOWN, or why not; "" for another kind."""
    if entry is None or not entry.background:
        return ""
    try:
        Client(entry).call("show", file=str(initial) if initial is not None else None)
    except DoorError as error:
        return f"{entry.folder.name} works in the background, but shows no window: {error}"
    return _SHOWN


def _open(workspace: pathlib.Path, initial: pathlib.Path | None) -> bool:
    """The folder's window, until it closes. True when it asks to be opened again."""
    _remember(workspace)
    core = open_workspace(workspace)
    window = build_window(core, initial)
    window.may_reopen = True
    failed = False
    prism.on_close_request(window.may_close)
    try:
        prism.run(window, title=f"Candide - {workspace.name}")
    except BaseException:
        failed = True
        raise
    finally:
        prism.on_close_request(None)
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
    start = start_window(RecentFolders())
    if said:
        start.message.value = said
    try:
        prism.run(start, title="Candide")
    finally:
        start.close()
    if start.chosen is not None:
        _replace_process(start.chosen)


def _replace_process(target: pathlib.Path) -> None:
    command = candide_command(target)
    os.execv(command[0], command)


def _remember(workspace: pathlib.Path) -> None:
    try:
        RecentFolders().add(workspace)
    except OSError:
        _LOGGER.exception("could not record %s as a recent folder", workspace)


if __name__ == "__main__":
    main()
