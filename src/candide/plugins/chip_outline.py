"""The whole chip's outline: where its blocks of memory, its multipliers, its pins and its clock lines are, as nextpnr knows them
when it runs a script of ours instead of a design. A chip's outline never changes, so it is written once and kept in Candide's
cache. Pure, but for that run and that file."""

from __future__ import annotations

import hashlib
import json
import logging
import pathlib
import subprocess
import tempfile
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from candide.core import fpga_tools
from candide.core.files import write_atomic
from candide.core.runner import RunHandle
from candide.core.syntax_download import default_folder
from candide.core.trust import Trust
from candide.plugins.chip_layout import LOGIC, Tile
from candide.plugins.fpga_boards import Board, chip_words, placer

_LOGGER = logging.getLogger(__name__)
SCRIPT = pathlib.Path(__file__).parent.parent / "hdl_helper" / "chip_outline.py"
VARIABLE = "CANDIDE_CHIP_OUTLINE"  # what the script is told to write
FOLDER = "chip"  # in Candide's cache folder: a file by chip
KINDS = ("logic", "memory", "arithmetic", "pins", "clocks", "other")
WORDS = {
    "logic": "an empty area of logic",
    "memory": "an empty block of memory",
    "arithmetic": "an empty block that multiplies",
    "pins": "a pin of the chip",
    "clocks": "an empty line for a clock",
    "other": "a part of the chip that does something else",
}
_LOGIC = {True: "#dde1ec", False: "#2c3248"}  # in a light window, in a dark one: most of a chip, so hardly seen
_COLOURS = {  # behind the cells, in quiet colours: apart from those of the modules
    "memory": "#5f8f84", "arithmetic": "#a38a5f", "pins": "#7d7398", "clocks": "#8f7286", "other": "#6b7078",
}
AS_USE = {  # what each kind of the outline is called in the list of what the chip has
    "logic": ("Logic", "Registers", "Small memories"),
    "memory": ("Memory blocks", "Large memories"),
    "arithmetic": ("Multipliers", "Adders"),
    "pins": ("Pins",),
    "clocks": ("Clock lines", "Clock makers (PLL)", "Fast clock of the chip", "Slow clock of the chip"),
}
MOST_TILES = 400_000
LARGEST = 9999  # a place on a chip goes from 0 to this
MOST_SECONDS = 60


def colour_of(kind: str, light: bool) -> str:
    return _LOGIC[light] if kind == LOGIC else _COLOURS[kind]


@dataclass(frozen=True)
class Outline:
    """The whole chip: the tiles it has, by kind, and how many of them high it is."""

    tiles: dict[str, tuple[Tile, ...]]
    height: int


def read(text: str) -> Outline:
    """The outline the script wrote; ValueError when it is not one."""
    try:
        said = json.loads(text)["tiles"]
        tiles = {kind: tuple(_place(each) for each in said.get(kind, ())) for kind in KINDS}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise ValueError("the chip's outline cannot be read") from error
    count = sum(len(places) for places in tiles.values())
    if not count:
        raise ValueError("the chip's outline says no tile")
    if count > MOST_TILES:
        raise ValueError(f"the chip's outline has more than {MOST_TILES} tiles")
    return Outline(tiles, max(y for places in tiles.values() for _x, y in places) + 1)


def _place(each) -> Tile:
    """One tile, as the script writes it: x and y, from 0."""
    try:
        x, y = each
    except (ValueError, TypeError) as error:
        raise ValueError(f"{each!r} is not a place on a chip") from error
    if type(x) is not int or type(y) is not int or not 0 <= x <= LARGEST or not 0 <= y <= LARGEST:
        raise ValueError(f"{each!r} is not a place on a chip")
    return x, y


def kind_of_use(name: str) -> str:
    """The kind of the outline a row of what the chip has is of; "other" for those it knows nothing of."""
    return next((kind for kind, names in AS_USE.items() if name in names), "other")


def outline_argv(board: Board, chip: dict[str, str], program: Callable[[str], str]) -> tuple[str, ...]:
    """nextpnr, run on the script instead of on a design: it needs nothing of the design to know the whole chip."""
    return (program(placer(board.family)), *chip_words(board.family, chip), "--run", str(SCRIPT))


def folder() -> pathlib.Path:
    """Where the outlines are kept: in Candide's cache folder, since they are made again."""
    return default_folder().parent / FOLDER


def kept(argv: Sequence[str], script: str) -> pathlib.Path:
    """The file of one chip: a hash of what chooses it, of the script, and of when nextpnr was installed: another may name more."""
    words = [*argv[1:], script, str(pathlib.Path(argv[0]).stat().st_mtime_ns)]
    digest = hashlib.sha256("\0".join(words).encode("utf-8")).hexdigest()[:32]
    return folder() / f"{digest}.json"


def _kept_outline(path: pathlib.Path) -> Outline | None:
    """That of a file Candide kept before; None when it is not there or says nothing."""
    try:
        return read(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class ChipOutlines:
    """Any thread. The outline of each chip, written by nextpnr once and read again from Candide's cache."""

    def __init__(self, root: pathlib.Path, board: Callable[[], Board | None], chip: Callable[[], str], runner, program: Callable[[str], str]):
        self._root, self._board, self._chip, self._runner, self._program = root, board, chip, runner, program
        self._lock = threading.Lock()
        self._asked: set[pathlib.Path] = set()  # a chip whose run failed is not asked for again
        self._running: dict[pathlib.Path, RunHandle] = {}
        self._stopped = False

    def outline(self, made: Callable[[], None]) -> Outline | None:
        """The one that is kept. Without it nextpnr is asked, once, and `made` is called when it has said it. None too when the project
        names no board, is not trusted, or anything goes wrong: what is shown is then what it was without an outline."""
        try:
            board = self._board()
            if board is None or not Trust().trusts(self._root):
                return None
            argv = outline_argv(board, board.chip(self._chip()), self._program)
            where = kept(argv, SCRIPT.read_text(encoding="utf-8"))
            if (found := _kept_outline(where)) is None and self._is_first(where):
                threading.Thread(target=self._make, args=(argv, where, made), name="chip-outline", daemon=True).start()
            return found
        except (OSError, ValueError) as error:  # a tool that is not installed, or what the project says of its chip
            _LOGGER.info("no outline of the chip: %s", error)
            return None

    def stop(self) -> None:
        with self._lock:
            self._stopped, running = True, list(self._running.values())
        for handle in running:
            handle.cancel()

    def _is_first(self, where: pathlib.Path) -> bool:
        with self._lock:
            first = where not in self._asked and not self._stopped
            self._asked.add(where)
            return first

    def _make(self, argv: tuple[str, ...], where: pathlib.Path, made: Callable[[], None]) -> None:
        try:
            where.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="writing", dir=where.parent) as folder:
                text = self._written(argv, where, pathlib.Path(folder) / where.name)
            read(text)
            write_atomic(where, text)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            _LOGGER.warning("no outline of the chip: %s", error)
            return
        made()

    def _written(self, argv: tuple[str, ...], where: pathlib.Path, path: pathlib.Path) -> str:
        """What nextpnr wrote, in at most MOST_SECONDS. It runs in the empty folder of `path`: its Python reads modules from where it is."""
        lines: list[str] = []
        with self._lock:
            if self._stopped:
                raise OSError("the project was closed")
            handle = self._runner.run(list(argv), path.parent, lines.append, {**fpga_tools.environment(), VARIABLE: str(path)})
            self._running[where] = handle
        try:
            code = handle.wait(MOST_SECONDS)
        except subprocess.TimeoutExpired:
            handle.cancel()
            raise
        finally:
            with self._lock:
                del self._running[where]
        if code or not path.is_file():
            raise OSError(next((line for line in lines if line), "nextpnr wrote no outline of the chip"))
        return path.read_text(encoding="utf-8")
