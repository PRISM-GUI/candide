import json
import logging
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

import duckdb

from candide.core.location import Location, Position, Range

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fact:
    kind: str
    location: Location
    source: str
    version: int | None
    message: str = ""
    value: float | None = None
    data: dict | None = None


_SCHEMA = """
create table if not exists facts(
    kind varchar, path varchar,
    start_line integer, start_char integer,
    end_line integer, end_char integer,
    source varchar, version integer,
    message varchar, value double, data json
)
"""

_COLUMNS = (
    "kind",
    "path",
    "start_line",
    "start_char",
    "end_line",
    "end_char",
    "source",
    "version",
    "message",
    "value",
    "data",
)


def _checked(sql: str) -> str:
    # DuckDB refuses a read-only connection to a file already open read-write in the same
    # process, so read-only is enforced by DuckDB's own statement classification instead.
    statements = duckdb.extract_statements(sql)
    if any(statement.type != duckdb.StatementType.SELECT for statement in statements):
        raise PermissionError(f"only SELECT statements are allowed: {sql!r}")
    return sql


def _row(fact: Fact) -> tuple:
    start = fact.location.range.start
    end = fact.location.range.end
    return (
        fact.kind,
        fact.location.path,
        start.line,
        start.character,
        end.line,
        end.character,
        fact.source,
        fact.version,
        fact.message,
        fact.value,
        json.dumps(fact.data) if fact.data is not None else None,
    )


def _fact(row: tuple) -> Fact:
    return Fact(
        kind=row[0],
        location=Location(
            row[1], Range(Position(row[2], row[3]), Position(row[4], row[5]))
        ),
        source=row[6],
        version=row[7],
        message=row[8],
        value=row[9],
        data=json.loads(row[10]) if row[10] is not None else None,
    )


class Facts:
    def __init__(self, path: pathlib.Path | None):
        self._connection = duckdb.connect(str(path) if path is not None else ":memory:")
        self._connection.execute("set enable_external_access = false")
        self._connection.execute("set lock_configuration = true")
        self._connection.execute(_SCHEMA)
        self._lock = threading.Lock()
        self._observers: list[Callable[[str], None]] = []

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def replace(self, source: str, path: str, facts: list[Fact]) -> None:
        with self._lock:
            self._connection.execute(
                "delete from facts where source = ? and path = ?", [source, path]
            )
            rows = [_row(fact) for fact in facts]
            if rows:
                self._connection.executemany(
                    f"insert into facts ({', '.join(_COLUMNS)}) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
        for callback in list(self._observers):
            try:
                callback(path)
            except Exception:
                _LOGGER.exception("facts observer failed")

    def replace_source(self, source: str, facts_by_path: dict[str, list[Fact]]) -> None:
        """All of `source`'s facts at once (a whole build's errors): each file that had some
        or now has some is told, so a file whose errors are gone refreshes too."""
        with self._lock:
            old = {
                row[0]
                for row in self._connection.execute(
                    "select distinct path from facts where source = ?", [source]
                ).fetchall()
            }
        for path in sorted(old | set(facts_by_path)):
            self.replace(source, path, facts_by_path.get(path, []))

    def clear(self, source: str) -> None:
        with self._lock:
            self._connection.execute("delete from facts where source = ?", [source])

    def of(self, path: str, kind: str | None = None) -> list[Fact]:
        sql = f"select {', '.join(_COLUMNS)} from facts where path = ?"
        parameters = [path]
        if kind is not None:
            sql += " and kind = ?"
            parameters.append(kind)
        with self._lock:
            rows = self._connection.execute(sql, parameters).fetchall()
        return [_fact(row) for row in rows]

    def query(self, sql: str) -> list[dict]:
        with self._lock:
            cursor = self._connection.execute(_checked(sql))
            if cursor.description is None:
                return []
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]

    def to_pandas(self, sql: str):
        with self._lock:
            return self._connection.execute(_checked(sql)).df()

    def observe(self, callback: Callable[[str], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe
