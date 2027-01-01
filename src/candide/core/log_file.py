"""A log read into a table by DuckDB, one row for each line, then asked for its entries over time, its patterns, or a part of it. One question at a
time. DuckDB's regular expressions (RE2) take a time in proportion to the text, whatever somebody's format or filter is."""

from __future__ import annotations

import contextlib
import datetime
import gzip
import pathlib
import re
import stat
import tempfile
import zlib
from collections.abc import Iterator, Mapping, Sequence
from typing import NamedTuple

import duckdb

from candide.core.log_format import FIELDS, LEVELS, Line, LogFormat

MOST_BYTES = 2 << 30
_MEMORY = "4GB"
_ON_DISK = "8GB"  # what a question may put aside there
_PIECE = 1 << 20
_TRIED = 500  # lines that say which format it is
_ENOUGH = 0.2  # of them read: tracebacks may be most of a log
_COLOURS = r"\x1b\[[0-9;?]*[A-Za-z]"
_STEPS = (0.001, 0.01, 0.1, 1, 5, 15, 60, 300, 900, 3600, 3 * 3600, 12 * 3600, 86400, 7 * 86400, 30 * 86400, 365 * 86400)
# What changes from one line to the next of the same kind, in this order.
_CHANGING = (
    ("<id>", r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    ("<ip>", r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    ("<hex>", r"\b0x[0-9a-fA-F]+\b|\b[0-9a-f]*(?:\d[a-f]|[a-f]\d)[0-9a-f]{6,}\b"),
    ("<n>", r"\b\d+(?:\.\d+)?"),
)


class LogError(ValueError):
    """The message says why, in one line."""


class Bar(NamedTuple):
    at: datetime.datetime
    level: str  # "" for none said
    count: int


class Entry(NamedTuple):
    line: int  # in the file, from 1
    at: datetime.datetime | None
    level: str
    source: str
    message: str


class Pattern(NamedTuple):
    text: str
    count: int
    level: str  # the worst of its entries
    first: int  # a line that has it


class LogFile:
    def __init__(self, path: pathlib.Path, formats: Mapping[str, LogFormat], format: str = ""):
        try:
            found = path.stat()
            if not stat.S_ISREG(found.st_mode):
                raise LogError(f"{path.name} is not a file")
            self._db = duckdb.connect(config={
                "memory_limit": _MEMORY, "max_temp_directory_size": _ON_DISK, "autoinstall_known_extensions": False})
            with _unpacked(path) as plain:
                if plain.stat().st_size > MOST_BYTES:
                    raise _too_large(path)
                self._read_lines(plain)
            self.format = format or self._found(formats)
            self._take_apart(formats.get(self.format), datetime.datetime.fromtimestamp(found.st_mtime).year)
        except (OSError, EOFError, zlib.error, duckdb.Error) as error:
            raise LogError(str(error).strip().split("\n")[0]) from error
        self.lines = self._one("SELECT count(*) FROM log")
        self.entries = self._one("SELECT count(*) FROM log WHERE line = entry")
        self.first, self.last = self._db.execute("SELECT min(moment), max(moment) FROM log").fetchone()

    def close(self) -> None:
        self._db.close()

    def bars(self, most: int = 120, where: str = "") -> tuple[float, list[Bar]]:
        """The entries by level in at most about `most` steps of time, and the seconds of a step."""
        if self.first is None:
            return 0.0, []
        span = (self.last - self.first).total_seconds()
        step = next((step for step in _STEPS if span / step <= most), span / most)
        condition, values = _matching(where)
        rows = self._db.execute(
            f"SELECT time_bucket(to_microseconds(?), moment) AS bar, level, count(*) FROM log WHERE line = entry AND moment IS NOT NULL AND {condition}"
            " GROUP BY ALL ORDER BY bar, level", [int(step * 1e6), *values]).fetchall()
        return step, [Bar(*row) for row in rows]

    def patterns(self, most: int = 200, where: str = "") -> list[Pattern]:
        """The kinds of messages, the most frequent first."""
        said = "message"
        for name, pattern in _CHANGING:
            said = f"regexp_replace({said}, {_quoted(pattern)}, '{name}', 'g')"
        condition, values = _matching(where)
        rows = self._db.execute(
            f"SELECT {said} AS pattern, count(*) AS n, min(list_position({list(LEVELS)}, level)), min(line) FROM log"
            f" WHERE line = entry AND {condition} GROUP BY pattern ORDER BY n DESC, min(line) LIMIT ?", [*values, most]).fetchall()
        return [Pattern(text, count, LEVELS[worst - 1] if worst else "", first) for text, count, worst, first in rows]

    def count(self, where: str = "") -> int:
        condition, values = _matching(where)
        return self._one(f"SELECT count(*) FROM log WHERE line = entry AND {condition}", values)

    def rows(self, first: int, count: int, where: str = "") -> list[Entry]:
        condition, values = _matching(where)
        rows = self._db.execute(
            f"SELECT line, moment, level, source, message FROM log WHERE line = entry AND {condition} ORDER BY line LIMIT ? OFFSET ?", [*values, count, first])
        return [Entry(*row) for row in rows.fetchall()]

    def text(self, entry: int) -> str:
        """All the lines of an entry: the traceback under an error."""
        return "\n".join(text for (text,) in self._db.execute("SELECT text FROM log WHERE entry = ? ORDER BY line", [entry]).fetchall())

    def _one(self, sql: str, values: Sequence = ()):
        return self._db.execute(sql, values).fetchone()[0]

    def _read_lines(self, path: pathlib.Path) -> None:
        for encoding in ("utf-8", "latin-1"):
            try:
                self._db.execute(
                    "CREATE OR REPLACE TABLE raw AS SELECT row_number() OVER () AS line,"
                    f" regexp_replace(coalesce(text, ''), {_quoted(_COLOURS)}, '', 'g') AS text"
                    " FROM read_csv(?, columns = {'text': 'VARCHAR'}, delim = '\x01', quote = '', escape = '', header = false, auto_detect = false,"
                    " null_padding = true, strict_mode = false, compression = 'none', encoding = ?)", [_only(path), encoding])
                return
            except duckdb.InvalidInputException:
                if encoding == "latin-1":
                    raise

    def _found(self, formats: Mapping[str, LogFormat]) -> str:
        """The format that reads the most of the first lines; of two, the one that says more of each."""
        tried = f"(SELECT text FROM raw WHERE text <> '' ORDER BY line LIMIT {_TRIED})"
        best, chosen = (_ENOUGH * self._one(f"SELECT count(*) FROM {tried}"), 0), ""
        for name, format in formats.items():
            fits = self._one(f"SELECT count(*) FILTER ({_fits(format)}) FROM {tried}")
            says = max((len(line.names) for line in format.read), default=len(FIELDS))
            if fits and (fits, says) > best:
                best, chosen = (fits, says), name
        return chosen

    def _take_apart(self, format: LogFormat | None, year: int) -> None:
        said = _said(format, year) if format else dict.fromkeys(FIELDS, "NULL") | {"message": "text"}
        fits = _fits(format) if format else "true"
        level = _level(format) if format else "''"
        self._db.execute(f"""CREATE TABLE log AS
            WITH taken AS (SELECT line, text, {fits} AS fits, {", ".join(f"{sql} AS {name}" for name, sql in said.items())} FROM raw)
            SELECT line, text, coalesce(max(CASE WHEN fits THEN line END) OVER (ORDER BY line), 1) AS entry,
                CASE WHEN fits THEN time END AS moment, CASE WHEN fits THEN {level} ELSE '' END AS level,
                coalesce(CASE WHEN fits THEN source END, '') AS source, coalesce(CASE WHEN fits THEN message END, text) AS message
            FROM taken ORDER BY line""")
        self._db.execute("DROP TABLE raw")


def _too_large(path: pathlib.Path) -> LogError:
    return LogError(f"{path.name} has more than {MOST_BYTES >> 30} GB")


@contextlib.contextmanager
def _unpacked(path: pathlib.Path) -> Iterator[pathlib.Path]:
    """`path`, or for a .gz what is in it: unpacked here and not by DuckDB, which would not stop, a small file holding any amount."""
    if path.suffix.lower() != ".gz":
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="candide-log-") as folder:
        plain = pathlib.Path(folder) / "log"
        left = MOST_BYTES
        with gzip.open(path) as packed, plain.open("wb") as out:
            while piece := packed.read(_PIECE):
                left -= len(piece)
                if left < 0:
                    raise _too_large(path)
                out.write(piece)
        yield plain


def _only(path: pathlib.Path) -> str:
    """For DuckDB, to which a name with * or [ is a pattern of names."""
    return re.sub(r"[*?\[]", r"[\g<0>]", str(path))


def _quoted(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _matching(where: str) -> tuple[str, list[str]]:
    """A filter of somebody: a regular expression, or words when it is not one; small letters match capitals too."""
    if not where:
        return "true", []
    try:
        duckdb.execute("SELECT regexp_matches('', ?, 'i')", [where])
    except duckdb.Error:
        return "contains(lower(text), lower(?))", [where]
    return "regexp_matches(text, ?, 'i')", [where]


def _fits(format: LogFormat) -> str:
    if format.kind == "json":
        return "text LIKE '{%' AND json_valid(text)"
    if format.kind == "logfmt":
        return " AND ".join(f"regexp_matches(text, {_quoted(_pair(format.keys[name]))})" for name in ("level", "message") if name in format.keys)
    return "(" + " OR ".join(f"regexp_matches(text, {_quoted(line.pattern)})" for line in format.read) + ")"


def _said(format: LogFormat, year: int) -> dict[str, str]:
    """The SQL of each field."""
    if format.kind == "line":
        return {name: _first_line_with(format.read, name, year) for name in FIELDS}
    return {name: _keyed(format, name, year) for name in FIELDS}


def _first_line_with(lines: Sequence[Line], name: str, year: int) -> str:
    cases = ""
    for line in lines:
        found = f"regexp_extract(text, {_quoted(line.pattern)}, {line.names.index(name) + 1})" if name in line.names else "NULL"
        cases += f" WHEN regexp_matches(text, {_quoted(line.pattern)}) THEN {_time(found, line.time, year) if name == 'time' else found}"
    return f"CASE{cases} END"


def _keyed(format: LogFormat, name: str, year: int) -> str:
    keys = format.keys.get(name, ())
    if not keys:
        return "NULL"
    if format.kind == "json":
        found = [f"json_extract_string(CASE WHEN json_valid(text) THEN text END, {_quoted(_pointer(key))})" for key in keys]
    else:
        found = [f"nullif(trim(regexp_extract(text, {_quoted(_pair((key,)))}, 1), '\"'), '')" for key in keys]
    said = f"coalesce({', '.join(found)})"
    return f"coalesce({_time(said, 'epoch', year)}, {_time(said, 'iso', year)})" if name == "time" else said


def _pointer(key: str) -> str:
    return '$."' + key.replace('"', "") + '"'


def _pair(keys: Sequence[str]) -> str:
    return r"(?:^|\s)(?:" + "|".join(keys) + r')=("(?:[^"\\]|\\.)*"|\S*)'


def _time(said: str, how: str, year: int) -> str:
    """The SQL of a time written as `how` (log_parts.toml). Without a year: the one of the file. Of several zones: UTC."""
    if not how:
        return "NULL"
    number = f"try_cast({said} AS DOUBLE)"
    start = "TIMESTAMP '1970-01-01'"
    if how == "iso":
        return f"try_cast(replace({said}, ',', '.') AS TIMESTAMP)"
    if how == "epoch":
        return f"CASE WHEN {number} > 1e8 THEN make_timestamp(CAST({number} / pow(1000, greatest(0, floor((log10({number}) - 8) / 3))) * 1e6 AS BIGINT)) END"
    if how == "elapsed_s":
        return f"{start} + to_microseconds(CAST({number} * 1e6 AS BIGINT))"
    if how == "elapsed_ms":
        return f"{start} + to_microseconds(CAST({number} * 1e3 AS BIGINT))"
    if how == "elapsed_clock":
        return f"{start} + try_cast(replace({said}, ',', '') AS INTERVAL)"
    plain = f"regexp_replace(replace({said}, ',', '.'), '\\s+', ' ', 'g')"
    formats = [how, how.removesuffix(".%f")]
    if "%Y" not in how:
        plain, formats = f"'{year} ' || {plain}", [f"%Y {format}" for format in formats]
    return f"try_strptime({plain}, {formats})"


def _level(format: LogFormat) -> str:
    cases = "".join(f" WHEN regexp_full_match(lower(level), {_quoted(words)}) THEN '{level}'" for level in LEVELS if (words := format.words(level)))
    return f"CASE{cases} ELSE '' END"
