"""The `candide` command: `candide FILE` opens FILE, creating it on the first save."""

import argparse
import pathlib

import prism

from candide import __version__
from candide.app import Editor


def main(argv=None):
    parser = argparse.ArgumentParser(prog="candide", description="A code editor where AI agents are peers.")
    parser.add_argument("file", type=pathlib.Path, help="the file to open")
    parser.add_argument("--version", action="version", version=f"candide {__version__}")
    args = parser.parse_args(argv)
    prism.run(Editor(args.file.resolve()), title=f"Candide - {args.file.name}")


if __name__ == "__main__":
    main()
