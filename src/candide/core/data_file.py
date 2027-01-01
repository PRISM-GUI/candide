"""A file of rows and columns (CSV, TSV, JSON lines, Parquet), or a table of one that holds several (tables.py), read into memory by DuckDB, then asked for a part of its
rows, their order, or the points of a plot. `rows` and `order` are for one thread, all else for another."""

from __future__ import annotations

import array
import math
import pathlib
import sqlite3
import threading
import zipfile
from collections.abc import Sequence
from typing import NamedTuple
from xml.etree import ElementTree

import duckdb

from candide.core import tables

MOST_ROWS = 2_000_000
MOST_POINTS = 200_000
MOST_CELLS = 2_000_000  # of an image
_MOST_BYTES = 2 << 30
_MEMORY = "4GB"
_LONGEST = 300  # letters of a cell
_SECONDS = 30.0  # for one question
_READERS = {
    ".csv": "read_csv(?, sample_size = 50000)",
    ".value": "read_csv(?, sample_size = 50000, header = true)",  # of a paused program (dap/value_table.py)
    ".tsv": "read_csv(?, sample_size = 50000)",
    ".jsonl": "read_json(?, format = 'newline_delimited')",
    ".ndjson": "read_json(?, format = 'newline_delimited')",
    ".parquet": "read_parquet(?)",
}
SUFFIXES = (*(suffix for suffix in _READERS if suffix != ".value"), *tables.SUFFIXES)
_NUMBERS = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT", "DOUBLE", "DECIMAL")
_TIMES = ("DATE", "TIMESTAMP")


class DataError(ValueError):
    """The message says why, in one line."""


class Column(NamedTuple):
    name: str
    type: str

    @property
    def is_number(self) -> bool:
        return self.type.startswith(_NUMBERS)

    @property
    def is_time(self) -> bool:
        return self.type.startswith(_TIMES)


class Points(NamedTuple):
    x: list[float]
    y: list[list[float]]  # of each column; nan where it has no value
    among: int  # 1: all the rows; n: the lowest and the highest among n


class Grid(NamedTuple):
    cells: memoryview | None  # rows by columns; None without a row
    among: int  # as Points


class DataFile:
    def __init__(self, path: pathlib.Path, table: str = ""):
        """`table`: of a file that has several, the first one when it has none of that name."""
        if not path.is_file():
            raise DataError(f"{path.name} is no file")
        if (size := path.stat().st_size) > _MOST_BYTES:
            raise DataError(f"{path.name} is too large to be shown: {size >> 20} MB")
        self._database = duckdb.connect(":memory:", config={"memory_limit": _MEMORY})
        self._pages = self._database.cursor()
        try:
            self.tables = tables.names(path) if path.suffix.lower() in tables.SUFFIXES else []
            self.table = table if table in self.tables else next(iter(self.tables), "")
            if self.table:
                tables.copy(path, self.table, self._database, MOST_ROWS + 1)
            elif path.suffix.lower() in _READERS:
                read = f"select * from {_READERS[path.suffix.lower()]} limit {MOST_ROWS + 1}"
                self._database.execute(f"create table data as {read}", [tables.only(path)])
            else:
                raise tables.TablesError(f"{path.name} has no table")
        except (duckdb.Error, tables.TablesError, OSError, sqlite3.Error, zipfile.BadZipFile, ElementTree.ParseError) as error:
            self.close()
            raise DataError(_first_line(error)) from error
        # What the user types from here on is SQL: it reads this table and nothing else.
        self._database.execute("set enable_external_access = false")
        self._database.execute("set lock_configuration = true")
        self.cut = self._count("data") > MOST_ROWS  # the rest of the file is left out
        self._database.execute(f"delete from data where rowid >= {MOST_ROWS}")
        self.columns = [Column(name, type_) for name, type_, *_ in self._database.execute("describe data").fetchall()]
        self.where("")

    def close(self) -> None:
        self._database.close()

    def where(self, condition: str) -> int:
        """Shows only the rows `condition` holds for, or in the order it ends with (`order by x`); "": all. Their number."""
        said = condition.strip().rstrip(";")
        after = "" if not said else said if said.lower().startswith(("order by ", "where ")) else f"where {said}"
        try:
            if len(self._database.extract_statements(f"select 1 {after}")) != 1:
                raise DataError("One condition at a time, without a ;")
            # simplify: the rows are copied, for pages to be found by their number at once: twice the memory
            if after:
                self._database.execute(f"create or replace table shown as select * from data {after}")
        except duckdb.Error as error:
            raise DataError(_first_line(error)) from error
        self._shown = "shown" if after else "data"
        self.count = self._count(self._shown)
        return self.count

    def rows(self, first: int, count: int) -> list[tuple[str, ...]]:
        """As text; "" for no value."""
        cells = ", ".join(f"coalesce(left(cast({_name(column.name)} as varchar), {_LONGEST}), '')" for column in self.columns)
        asked = f"select {cells} from {self._shown} where rowid >= ? and rowid < ? order by rowid"
        return self._pages.execute(asked, [first, first + count]).fetchall()

    def summary(self) -> list[dict]:
        """Of each column: its type, its least and greatest value, its mean, and how much is missing."""
        asked = f"select column_name, column_type, min, max, avg, null_percentage from (summarize {self._shown})"
        heads = ("name", "type", "least", "most", "mean", "missing_percent")
        found = [dict(zip(heads, (name, type_, *(_short(value) for value in ends), float(missing)))) for name, type_, *ends, missing in self._database.execute(asked).fetchall()]
        return [{head: value for head, value in each.items() if value is not None} for each in found]

    def ask(self, sql: str, most: int) -> tuple[list[str], list[list], bool]:
        """The answer to one SELECT about the table `data`: its columns, at most `most` rows, and whether these are all."""
        stop = threading.Timer(_SECONDS, self._database.interrupt)
        stop.daemon = True
        stop.start()
        try:
            statements = self._database.extract_statements(sql)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                raise DataError("One SELECT at a time")
            answer = self._database.execute(statements[0])
            rows = answer.fetchmany(most + 1)
            return [name for name, *_ in answer.description], [[_told(value) for value in row] for row in rows[:most]], len(rows) <= most
        except duckdb.InterruptException as error:
            raise DataError(f"It was not done in {_SECONDS:.0f} s") from error
        except duckdb.Error as error:
            raise DataError(_first_line(error)) from error
        finally:
            stop.cancel()

    def order(self, column: int, descending: bool) -> list[int]:
        """The rows, by the values of a column; those without one last."""
        way = "desc" if descending else "asc"
        asked = f"select rowid from {self._shown} order by {_name(self.columns[column].name)} {way} nulls last, rowid"
        return self._pages.execute(asked).fetchnumpy()["rowid"].tolist()

    def points(self, x: str | None, y: Sequence[str]) -> Points:
        """`x`: None for the number of the row. Of more than MOST_POINTS rows, those with the lowest and the highest
        values of each few, so that no spike is lost."""
        across = "cast(rowid as double)" if x is None else self._as_number(x)
        numbers = [self._as_number(each) for each in y]
        among = 1 if self.count <= MOST_POINTS else -(-self.count * 2 * len(y) // MOST_POINTS)
        kept = "" if among == 1 else f" and rowid in ({self._extremes(numbers, across, among)})"
        asked = f"select {', '.join([across, *numbers])} from {self._shown} where {across} is not null{kept} order by rowid"
        found = self._database.execute(asked).fetchall()
        nan = float("nan")
        lines = [[nan if value is None else value for value in column] for column in zip(*found)] or [[] for _ in range(1 + len(y))]
        return Points(lines[0], lines[1:], among)

    def grid(self, names: Sequence[str]) -> Grid:
        """Of many columns, for an image. Of more than MOST_CELLS, one row of each few."""
        among = -(-self.count * len(names) // MOST_CELLS) or 1
        numbers = ", ".join(self._as_number(each) for each in names)
        found = self._database.execute(f"select {numbers} from {self._shown} where rowid % {among} = 0 order by rowid").fetchall()
        nan = float("nan")
        cells = array.array("f", (nan if value is None else value for row in found for value in row))
        return Grid(memoryview(cells).cast("B").cast("f", (len(found), len(names))) if found else None, among)

    def _extremes(self, numbers: list[str], across: str, among: int) -> str:
        """The rows to keep of each `among`; the first one where a column has no value at all, for the hole to show."""
        ends = [
            f"coalesce({which}(rowid, {number}) filter (where not isnan({number})), min(rowid))"
            for number in numbers for which in ("arg_min", "arg_max")
        ]
        return f"select unnest([{', '.join(ends)}]) from {self._shown} where {across} is not null group by rowid // {among}"

    def _as_number(self, name: str) -> str:
        column = next(column for column in self.columns if column.name == name)
        return f"epoch({_name(name)})" if column.is_time else f"cast({_name(name)} as double)"

    def _count(self, table: str) -> int:
        return self._database.execute(f"select count(*) from {table}").fetchone()[0]


def _name(column: str) -> str:
    return '"' + column.replace('"', '""') + '"'


def _short(value: object) -> str | None:
    return None if value is None else str(value)[:_LONGEST]


def _told(value: object) -> object:
    """As JSON has it."""
    return value if value is None or isinstance(value, (bool, int)) or (isinstance(value, float) and math.isfinite(value)) else _short(value)


def _first_line(error: Exception) -> str:
    return next((line.strip() for line in str(error).splitlines() if line.strip()), "It cannot be read")
