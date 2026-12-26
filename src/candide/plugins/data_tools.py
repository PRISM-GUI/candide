"""What a data file holds, for agents: the tables and the variables that the user sees in a tab, which are no text to read."""

from __future__ import annotations

import pathlib

from candide.core import data_file, science_file
from candide.core.core import Core
from candide.core.data_file import DataError, DataFile
from candide.core.files import is_own_file

_FIRST_ROWS = 5
_MOST_ROWS = 500  # told at once
_MOST_TOLD = 100  # attributes of a science file


class DataTools:
    def __init__(self, core: Core):
        self._root = core.workspace.root
        core.commands.command("data.about")(self.about)
        core.commands.command("data.query")(self.query)

    def about(self, path: str, table: str = "") -> dict:
        """What a data file of the project holds. CSV, TSV, JSON lines, Parquet, SQLite, DuckDB, Excel: the number of rows, the first ones, and of
        each column its type, its least and greatest value, its mean and how much is missing; `table`: of a file that has several. CDF, HDF5, NetCDF,
        FITS: the variables, with their shape and unit, and the file's attributes."""
        file = self._file(path)
        if path.lower().endswith(science_file.SUFFIXES):
            held = science_file.contents(self._root, file)
            return {"variables": [each._asdict() for each in held.variables], "about": dict(list(held.about.items())[:_MOST_TOLD])}
        data = DataFile(file, table)
        try:
            told = {"rows": data.count, "columns": data.summary(), "first_rows": data.rows(0, _FIRST_ROWS)}
            return {**told, **({"table": data.table, "tables": data.tables} if data.tables else {}), **_cut(data)}
        finally:
            data.close()

    def query(self, path: str, sql: str, table: str = "", most: int = 100) -> dict:
        """The answer to a SELECT of DuckDB's SQL about a CSV, TSV, JSON lines, Parquet, SQLite, DuckDB or Excel file of the project, whose rows are the table
        `data`: "select station, avg(speed) from data group by station". The file does not change. At most `most` rows, 500 at the most."""
        file = self._file(path)
        if path.lower().endswith(science_file.SUFFIXES):
            raise DataError("data.about tells the variables of such a file; its values are for a program to read")
        data = DataFile(file, table)
        try:
            columns, rows, is_all = data.ask(sql, min(max(most, 1), _MOST_ROWS))
            return {"columns": columns, "rows": rows, **({} if is_all else {"more": f"There are more than these {len(rows)} rows"}), **_cut(data)}
        finally:
            data.close()

    def _file(self, path: str) -> pathlib.Path:
        if not is_own_file(self._root, path):
            raise DataError(f"{path} is no file of the project")
        return self._root / path


def _cut(data: DataFile) -> dict:
    return {"cut": f"Only the first {data_file.MOST_ROWS:,} rows of the file were read"} if data.cut else {}


def activate(core: Core) -> None:
    DataTools(core)
