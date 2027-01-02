"""A log read into a table by DuckDB, one row for each line, then asked for its entries over time, its patterns, or a part of it. `rows`, `order`
and `text` are for one thread, all else for another. DuckDB's regular expressions (RE2) take a time in proportion to the text, whatever somebody's format or filter is."""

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
PLAIN = "plain"  # the format that reads nothing: each line an entry
_NAMED_LOG = re.compile(r"\.log(\.\d+)?(\.gz)?$", re.IGNORECASE)
_LONGEST = 2000  # letters of a message in a row
_MOST_LINES = 1000  # of an entry
_STEPS = (0.001, 0.01, 0.1, 1, 2, 5, 10, 30, 60, 120, 300, 600, 1800, 3600, 3 * 3600, 12 * 3600, 86400, 7 * 86400, 30 * 86400, 365 * 86400)
_BADNESS = f"nullif(list_position({list(LEVELS)}, level), 0)"  # 1 for the worst, NULL for none said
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


class Wanted(NamedTuple):
    """A part of the entries: all that is said of them holds."""

    words: str = ""  # a regular expression, or words when it is not one, in any line of the entry
    level: str = ""  # this bad or worse
    pattern: str = ""  # a Pattern's text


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
        self._db = duckdb.connect(config={
            "memory_limit": _MEMORY, "max_temp_directory_size": _ON_DISK, "autoinstall_known_extensions": False,
            "temp_directory": str(pathlib.Path(tempfile.gettempdir()) / "candide-duckdb")})
        self._pages = self._db.cursor()
        try:
            self._read(path, formats, format)
        except BaseException as error:
            self.close()
            if isinstance(error, (OSError, EOFError, zlib.error, duckdb.Error)):
                raise LogError(str(error).strip().split("\n")[0]) from error
            raise

    def _read(self, path: pathlib.Path, formats: Mapping[str, LogFormat], format: str) -> None:
        found = path.stat()
        if not stat.S_ISREG(found.st_mode):
            raise LogError(f"{path.name} is not a file")
        with _unpacked(path) as plain:
            if plain.stat().st_size > MOST_BYTES:
                raise _too_large(path)
            self._read_lines(plain)
        self.format = "" if format == PLAIN else format or self._found(formats)
        self._take_apart(formats.get(self.format), datetime.datetime.fromtimestamp(found.st_mtime).year)
        self.lines = self._one("SELECT count(*) FROM log")
        self.entries = self._one("SELECT count(*) FROM log WHERE line = entry")
        self.first, self.last = self._db.execute("SELECT min(moment), max(moment) FROM log").fetchone()
        self.show(Wanted())

    def close(self) -> None:
        self._db.close()

    def show(self, wanted: Wanted) -> int:
        """What bars, patterns, rows and order are of, from now on. Their number."""
        condition, values = _matching(wanted)
        # simplify: the entries are copied, for a row to be found by its number at once
        self._db.execute(
            f"CREATE OR REPLACE TABLE shown AS SELECT line, moment, level, source, message FROM log WHERE line = entry AND {condition} ORDER BY line", values)
        self.count = self._one("SELECT count(*) FROM shown")
        return self.count

    def bars(self, most: int = 300) -> tuple[float, list[Bar]]:
        """The entries by level in at most about `most` steps of the log's time, and the seconds of a step."""
        if self.first is None:
            return 0.0, []
        span = (self.last - self.first).total_seconds()
        step = next((step for step in _STEPS if span / step <= most), span / most)
        rows = self._db.execute(
            "SELECT time_bucket(to_microseconds(?), moment, TIMESTAMP '1970-01-01') AS bar, level, count(*) FROM shown WHERE moment IS NOT NULL GROUP BY ALL ORDER BY bar, level",
            [int(step * 1e6)]).fetchall()
        return step, [Bar(*row) for row in rows]

    def levels(self) -> dict[str, int]:
        """How many entries of each, "" for none said."""
        return dict(self._db.execute("SELECT level, count(*) FROM shown GROUP BY level ORDER BY level").fetchall())

    def patterns(self, most: int = 200) -> list[Pattern]:
        """The kinds of messages, the most frequent first."""
        rows = self._db.execute(
            f"SELECT {_pattern_of('message')} AS pattern, count(*) AS n, min({_BADNESS}), min(line) FROM shown"
            " GROUP BY pattern ORDER BY n DESC, min(line) LIMIT ?", [most]).fetchall()
        return [Pattern(text, count, LEVELS[worst - 1] if worst else "", first) for text, count, worst, first in rows]

    def rows(self, first: int, count: int) -> list[Entry]:
        rows = self._pages.execute(
            f"SELECT line, moment, level, source, left(message, {_LONGEST}) FROM shown WHERE rowid >= ? AND rowid < ? ORDER BY rowid", [first, first + count])
        return [Entry(*row) for row in rows.fetchall()]

    def order(self, field: str, descending: bool) -> list[int]:
        """The numbers of the rows by a field of Entry; a level by how bad it is."""
        by = {"at": "moment", "level": f"coalesce({_BADNESS}, {len(LEVELS) + 1})"}.get(field) or {name: name for name in ("line", "source", "message")}[field]
        asked = f"SELECT rowid FROM shown ORDER BY {by} {'DESC' if descending else 'ASC'} NULLS LAST, rowid"
        return self._pages.execute(asked).fetchnumpy()["rowid"].tolist()

    def text(self, entry: int) -> str:
        """The lines of an entry, such as the traceback under an error: the first ones, when it is a whole file that no format reads."""
        found = self._pages.execute(f"SELECT left(text, {_LONGEST}) FROM log WHERE entry = ? ORDER BY line LIMIT {_MOST_LINES + 1}", [entry]).fetchall()
        return "\n".join([text for (text,) in found[:_MOST_LINES]] + ["\u2026 and more lines"] * (len(found) > _MOST_LINES))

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


def is_log(path: str) -> bool:
    """By its name: app.log, app.log.2, app.log.3.gz."""
    return _NAMED_LOG.search(path) is not None


def _matching(wanted: Wanted) -> tuple[str, list[str]]:
    """In words, small letters match capitals too."""
    conditions, values = [], []
    if wanted.words:
        conditions.append(f"line IN (SELECT entry FROM log WHERE {_has(wanted.words)})")
        values.append(wanted.words)
    if wanted.level:
        conditions.append(f"level IN ({', '.join(map(_quoted, LEVELS[: LEVELS.index(wanted.level) + 1]))})")
    if wanted.pattern:
        conditions.append(f"{_pattern_of('message')} = ?")
        values.append(wanted.pattern)
    return " AND ".join(conditions) or "true", values


def _has(words: str) -> str:
    try:
        duckdb.connect().execute("SELECT regexp_matches('', ?, 'i')", [words])
    except duckdb.Error:
        return "contains(lower(text), lower(?))"
    return "regexp_matches(text, ?, 'i')"


def _pattern_of(said: str) -> str:
    for name, pattern in _CHANGING:
        said = f"regexp_replace({said}, {_quoted(pattern)}, '{name}', 'g')"
    return said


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
    return f"try_strptime({plain}, [{', '.join(map(_quoted, formats))}])"


def _level(format: LogFormat) -> str:
    cases = "".join(f" WHEN regexp_full_match(lower(level), {_quoted(words)}) THEN '{level}'" for level in LEVELS if (words := format.words(level)))
    return f"CASE{cases} ELSE '' END"
