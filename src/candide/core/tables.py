"""Files that hold several tables: SQLite's and DuckDB's databases, Excel's sheets. One table at a time is copied into DuckDB, for
data_file.py to ask it. Nothing is written into the file, nor beside it."""

from __future__ import annotations

import csv
import datetime
import itertools
import pathlib
import re
import sqlite3
import tempfile
import time
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import closing
from xml.etree import ElementTree

import duckdb

SUFFIXES = (".sqlite", ".sqlite3", ".db", ".db3", ".gpkg", ".duckdb", ".xlsx", ".xlsm")
_SAID_OF_ANYTHING = (".db", ".db3")
_SHEETS = (".xlsx", ".xlsm")
_NOTHING = "\\N"  # what stands for no value in the text handed to DuckDB
_MOST_XML = 1 << 30  # bytes of a sheet, unpacked
_MOST_TEXT = 2 << 30  # letters copied: a small file can hold a view, or a sheet, that never ends
_MOST_VALUE = 64 << 20  # bytes of a value in a SQLite database
_LONGEST = 10_000  # letters of a cell
_MOST_SECONDS = 60
_STEPS = 100_000  # of SQLite's, between two looks at the time
_DAY_ZERO = datetime.datetime(1899, 12, 30)  # of Excel's dates, but for the first two months of 1900
_DAY_ZERO_MAC = datetime.datetime(1904, 1, 1)
_IN_FORMAT = re.compile(r'"[^"]*"|\\.|\[[^\]]*\]')  # of a number's format, what is no code
_DATE_FORMATS = {*range(14, 23), *range(45, 48)}  # those Excel does not write down


class TablesError(ValueError):
    """The message says why the file cannot be read."""


def only(path: pathlib.Path) -> str:
    """For DuckDB's readers, to which a name with * or [ is a pattern of names: this file and no other."""
    return re.sub(r"[*?\[]", r"[\g<0>]", str(path))


def may_be_text(path: pathlib.Path) -> bool:
    """A .db file is often no database: a list of a laboratory's records, a zone of a name server..."""
    if path.suffix.lower() not in _SAID_OF_ANYTHING:
        return False
    try:
        with path.open("rb") as file:
            head = file.read(4096)
    except OSError:
        return False
    return bool(head) and b"\0" not in head


def names(path: pathlib.Path) -> list[str]:
    if path.suffix.lower() in _SHEETS:
        with _unpacked(path) as book:
            return [name for name, _part in _sheets(book)]
    if _is_duckdb(path):
        with closing(duckdb.connect(":memory:")) as database:
            _attach(database, path)
            return [name for (name,) in database.execute("select table_name from duckdb_tables() where database_name = 'other' order by 1").fetchall()]
    with closing(_sqlite(path)) as database:
        asked = "select name from sqlite_master where type in ('table', 'view') and name not like 'sqlite\\_%' escape '\\' order by type, name"
        return [name for (name,) in database.execute(asked)]


def copy(path: pathlib.Path, name: str, into: duckdb.DuckDBPyConnection, most: int) -> None:
    """Makes the table `data` of `into`: the first `most` rows of the one called `name`."""
    if path.suffix.lower() in _SHEETS:
        with _unpacked(path) as book:
            _typed_in(into, _rows_of_sheet(book, name), most)
    elif _is_duckdb(path):
        _attach(into, path)
        into.execute(f"create table data as select * from other.{_named(into, name)} limit {most}")
        into.execute("detach other")
    else:
        with closing(_sqlite(path)) as database:
            columns = [each[0] for each in database.execute(f"select * from {_quoted(name)} limit 0").description]
            rows = database.execute(f"select {', '.join(map(_shortened, columns))} from {_quoted(name)}")
            _typed_in(into, itertools.chain([columns], rows), most)


def _typed_in(into: duckdb.DuckDBPyConnection, rows: Iterator[Iterable], most: int) -> None:
    """As text that DuckDB reads: it finds the kind of each column, which neither SQLite nor Excel holds to."""
    head = _heads(next(rows, ["empty"]))
    with tempfile.TemporaryDirectory(prefix="candide-table-") as folder:
        file = pathlib.Path(folder) / "table.csv"
        left = _MOST_TEXT
        with file.open("w", encoding="utf-8", newline="") as out:
            write = csv.writer(out)
            write.writerow(head)
            for _, row in zip(range(most), rows):
                cells = [_as_text(value) for value in row][: len(head)]
                cells += [_NOTHING] * (len(head) - len(cells))
                left -= sum(map(len, cells)) + len(cells)
                if left < 0:
                    raise TablesError("the table is too large to be shown")
                write.writerow(cells)
        read = "read_csv(?, header = true, delim = ',', quote = '\"', escape = '\"', nullstr = '\\N', sample_size = 50000)"
        try:
            into.execute(f"create table data as select * from {read}", [str(file)])
        except duckdb.Error:  # a column that changes its kind after many rows
            into.execute(f"create table data as select * from {read[:-1]}, all_varchar = true)", [str(file)])


def _heads(names: Iterable) -> list[str]:
    """One for each column, no two alike."""
    found: list[str] = []
    for number, name in enumerate(names, 1):
        said = str(name).strip() if name is not None else ""
        head = said or f"column {number}"
        told, tries = head, number - 1
        while any(told.lower() == each.lower() for each in found):
            tries += 1
            told = f"{head} ({tries})"
        found.append(told)
    return found


def _as_text(value) -> str:
    return _NOTHING if value is None else str(value)


# Databases


def _is_duckdb(path: pathlib.Path) -> bool:
    with path.open("rb") as file:
        start = file.read(16)
    if start == b"SQLite format 3\0" or not start:
        return False
    if start[8:12] != b"DUCK":
        raise TablesError(f"{path.name} is neither a SQLite nor a DuckDB database")
    return True


def _sqlite(path: pathlib.Path) -> sqlite3.Connection:
    path = path.resolve()
    is_written = path.with_name(f"{path.name}-wal").exists()  # by a program, now: else SQLite would leave files of its own beside it
    database = sqlite3.connect(f"{path.as_uri()}?mode=ro{'' if is_written else '&immutable=1'}", uri=True)
    try:
        database.text_factory = lambda text: text.decode("utf-8", errors="replace")
        database.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MOST_VALUE)
        database.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 100)  # a long one takes for ever, in one of SQLite's steps
        end = time.monotonic() + _MOST_SECONDS
        database.set_progress_handler(lambda: time.monotonic() > end, _STEPS)
        database.execute("pragma trusted_schema = off")  # its views and tables call nothing but SQLite's own harmless functions
        database.execute("select count(*) from sqlite_master")
    except sqlite3.Error as error:
        database.close()
        raise TablesError(f"{path.name}: {error}") from error
    return database


def _shortened(column: str) -> str:
    """Cut by SQLite, one value at a time: a row may hold hundreds of large ones."""
    name = _quoted(column)
    return f"case typeof({name}) when 'blob' then '(' || length({name}) || ' bytes)' when 'text' then substr({name}, 1, {_LONGEST}) else {name} end"


def _attach(database: duckdb.DuckDBPyConnection, path: pathlib.Path) -> None:
    database.execute(f"attach '{str(path).replace(chr(39), chr(39) * 2)}' as other (type duckdb, read_only)")


def _named(database: duckdb.DuckDBPyConnection, name: str) -> str:
    schema = database.execute("select schema_name from duckdb_tables() where database_name = 'other' and table_name = ?", [name]).fetchone()[0]
    return f"{_quoted(schema)}.{_quoted(name)}"


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# Excel's sheets (ECMA-376): a zip of XML files


def _unpacked(path: pathlib.Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as error:
        raise TablesError(f"{path.name} is no Excel file, or one with a password") from error


def _elements(book: zipfile.ZipFile, part: str, wanted: str) -> Iterator[ElementTree.Element]:
    """Those named `wanted` of a file of the zip, one after the other and then forgotten."""
    if part not in book.namelist():
        return
    if book.getinfo(part).file_size > _MOST_XML:
        raise TablesError("the sheet is too large to be shown")
    with book.open(part) as file:
        for _event, element in ElementTree.iterparse(file):
            if _plain(element.tag) == wanted:
                yield element
                element.clear()


def _plain(tag: str) -> str:
    return tag.rpartition("}")[2]


def _sheets(book: zipfile.ZipFile) -> list[tuple[str, str]]:
    """The name of each, and its file."""
    parts = {each.get("Id"): each.get("Target", "") for each in _elements(book, "xl/_rels/workbook.xml.rels", "Relationship")}
    found = []
    for sheet in _elements(book, "xl/workbook.xml", "sheet"):
        part = parts.get(next((value for key, value in sheet.items() if key.endswith("}id")), None))
        if part is not None:
            found.append((sheet.get("name", ""), part.lstrip("/") if part.startswith("/") else f"xl/{part}"))
    return found


def _rows_of_sheet(book: zipfile.ZipFile, name: str) -> Iterator[list]:
    """From the first row that has something."""
    part = dict(_sheets(book))[name]
    texts = ["".join(each.text or "" for each in text.iter() if _plain(each.tag) == "t") for text in _elements(book, "xl/sharedStrings.xml", "si")]
    dates = _date_styles(book)
    zero = next((_DAY_ZERO_MAC for each in _elements(book, "xl/workbook.xml", "workbookPr") if each.get("date1904") in ("1", "true")), _DAY_ZERO)
    for row in _elements(book, part, "row"):
        cells: list = []
        for cell in (each for each in row if _plain(each.tag) == "c"):
            column = _column(cell.get("r", ""))
            cells.extend([None] * ((len(cells) if column is None else column) - len(cells)))
            cells.append(_value(cell, texts, dates, zero))
        if any(cell is not None for cell in cells):
            yield cells


def _column(place: str) -> int | None:
    """From 0, of a cell called B7."""
    number = 0
    for letter in place.rstrip("0123456789"):
        number = 26 * number + ord(letter) - ord("A") + 1
    return number - 1 if 0 < number <= 16384 else None


def _value(cell: ElementTree.Element, texts: list[str], dates: set[int], zero: datetime.datetime):
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return "".join(each.text or "" for each in cell.iter() if _plain(each.tag) == "t")
    said = next((each.text for each in cell if _plain(each.tag) == "v"), None)
    if said is None:
        return None
    if kind == "s":
        return texts[int(said)] if said.isdigit() and int(said) < len(texts) else None
    if kind == "b":
        return said == "1"
    if kind == "n" and int(cell.get("s", 0)) in dates:
        try:
            return zero + datetime.timedelta(seconds=round(float(said) * 86400))
        except (ValueError, OverflowError):
            return said
    return said


def _date_styles(book: zipfile.ZipFile) -> set[int]:
    """The styles that show a number as a date or a time."""
    formats = {int(each.get("numFmtId", 0)): each.get("formatCode", "") for each in _elements(book, "xl/styles.xml", "numFmt")}
    told = _DATE_FORMATS | {number for number, code in formats.items() if re.search("[ymdhs]", _IN_FORMAT.sub("", code), re.IGNORECASE)}
    styles = next(_elements(book, "xl/styles.xml", "cellXfs"), None)
    return {n for n, each in enumerate(styles if styles is not None else ()) if int(each.get("numFmtId", 0)) in told}
