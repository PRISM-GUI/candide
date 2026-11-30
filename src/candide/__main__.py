"""The `candide` command: `candide [DIR|FILE]` opens a folder or one file."""

import argparse
import pathlib

import prism

from candide import __version__
from candide.app import build_window
from candide.core.core import open_workspace


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="candide", description="A code editor where AI agents are peers."
    )
    parser.add_argument(
        "path",
        type=pathlib.Path,
        nargs="?",
        default=pathlib.Path.cwd(),
        help="a folder to open, or a file to open in its folder",
    )
    parser.add_argument("--version", action="version", version=f"candide {__version__}")
    args = parser.parse_args(argv)
    target = args.path.resolve()
    workspace = target if target.is_dir() else target.parent
    initial = None if target.is_dir() else target
    core = open_workspace(workspace)
    window = build_window(core, initial)
    try:
        prism.run(window, title=f"Candide - {workspace.name}")
    finally:
        window.close()


if __name__ == "__main__":
    main()
