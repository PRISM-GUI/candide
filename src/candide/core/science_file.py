"""CDF, HDF5, NetCDF and FITS files, read by science_helper/read_science.py in a process of its own: with the project's Python,
where such packages are, else with Candide's."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from typing import NamedTuple

from candide.core.trust import Trust
from candide.core.workspace import environment_python

SUFFIXES = (".cdf", ".h5", ".hdf5", ".he5", ".nc", ".nc4", ".fits", ".fit", ".fts", ".fits.gz", ".fit.gz", ".fts.gz")
HELPER = pathlib.Path(__file__).parent.parent / "science_helper" / "read_science.py"
_SECONDS = 120.0
_MOST_BYTES = 200_000_000  # the helper gives a sixth of it at most


class ScienceError(Exception):
    """Why nothing is shown, for the user."""


class MissingPackage(ScienceError):
    def __init__(self, package: str):
        super().__init__(f"Reading it needs {package} in the project's Python")
        self.package = package


class Variable(NamedTuple):
    name: str
    type: str
    shape: list[int]
    unit: str
    about: str
    against: str  # the variable its rows go along, often the time; "" when not said
    across: str  # the same for its columns: energies, components
    is_support: bool  # no data itself: a time, an axis, a label
    is_drawn: bool


class Contents(NamedTuple):
    variables: list[Variable]
    about: dict[str, str]  # the file's own attributes


class Series(NamedTuple):
    said: dict  # the first line the helper wrote
    x: memoryview  # doubles
    curves: list[memoryview]  # empty for a grid
    levels: memoryview | None = None  # the edges of a grid's columns: one more than these
    grid: memoryview | None = None  # rows by columns, floats


def contents(root: pathlib.Path, path: pathlib.Path) -> Contents:
    """Blocks: for a worker thread, as `series`."""
    head, _rest = _ask(root, "tell", str(path))
    return Contents([Variable(**each) for each in head["variables"]], head["about"])


def series(root: pathlib.Path, path: pathlib.Path, name: str, picked: dict | None = None) -> Series:
    """`picked`: how more than two axes are drawn, as science_helper/read_science.py says."""
    said, rest = _ask(root, "give", str(path), name, json.dumps(picked or {}))
    rows, columns = said["rows"], said["columns"]
    is_grid = said["is_grid"]
    start = rows + (columns + 1 if is_grid else 0)
    if len(rest) != 8 * start + (4 if is_grid else 8) * rows * columns:
        raise ScienceError("what was read was cut short")
    if is_grid:
        doubles, grid = memoryview(rest)[: 8 * start].cast("d"), memoryview(rest)[8 * start :]
        return Series(said, doubles[:rows], [], doubles[rows:], grid.cast("f", (rows, columns)))
    doubles = memoryview(rest).cast("d")
    return Series(said, doubles[:rows], [doubles[at : at + rows] for at in range(start, len(doubles), rows)])


def _ask(root: pathlib.Path, *asked: str) -> tuple[dict, bytes]:
    missing = None
    for python in _pythons(root):
        try:
            done = subprocess.run([str(python), "-I", str(HELPER), *asked], capture_output=True, stdin=subprocess.DEVNULL, timeout=_SECONDS)
        except subprocess.TimeoutExpired:
            raise ScienceError(f"it was not read in {_SECONDS:.0f} s") from None
        except OSError as error:
            raise ScienceError(f"{python} does not start: {error.strerror}") from None
        if len(done.stdout) > _MOST_BYTES:
            raise ScienceError("it is too large")
        head, _, rest = done.stdout.partition(b"\n")
        try:
            said = json.loads(head)
        except ValueError:
            raise ScienceError("the program that reads it ended: the file may be damaged") from None
        if "failed" in said:
            raise ScienceError(said["failed"])
        if "missing" not in said:
            return said, rest
        missing = missing or said["missing"]
    raise MissingPackage(missing)


def _pythons(root: pathlib.Path) -> list[pathlib.Path]:
    """The project's own first, when the user trusts it: it is a program of the project."""
    own = environment_python(root) if Trust().trusts(root) else None
    return [*([own] if own is not None else []), pathlib.Path(sys.executable)]
