import contextlib
import datetime
import decimal
import json
import logging
import pathlib
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import duckdb

from candide.core.facts_history import RUN_COLUMNS, SCHEMA as HISTORY_SCHEMA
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

# By default each open project starts a thread a processor and 64 more, that wait. A million rows are no slower with two.
_FEW_THREADS = {"threads": 2, "async_threads": 1}
_MOST_KEPT = 1_000_000  # facts in the history
_LAST_RUNS = 50  # of each source, however much they hold
_OLD_RUNS = """
create or replace temp table old_runs as
with sizes as (
    select runs.run, runs.source, count(fact_history.run) as facts
    from runs left join fact_history on fact_history.run = runs.run group by all
), ranked as (
    select run, source, sum(facts) over (order by run desc) as so_far,
           row_number() over (partition by source order by run desc) as nth
    from sizes
)
select run from ranked where so_far > ? and nth > ? and source <> 'snapshot'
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


def _plain(value):
    """DuckDB gives `1.5` as a Decimal, which is no number to a plot, nor to JSON."""
    return float(value) if isinstance(value, decimal.Decimal) else value


class Facts:
    def __init__(self, path: pathlib.Path | None):
        self._connection = duckdb.connect(str(path) if path is not None else ":memory:", config=_FEW_THREADS)
        self._connection.execute("set enable_external_access = false")
        self._connection.execute("set lock_configuration = true")
        for statement in (_SCHEMA, *HISTORY_SCHEMA):
            self._connection.execute(statement)
        self._forget_old_runs()
        self._lock = threading.Lock()
        # The window reads through its own: a write to the disk by a background job does not hold it.
        self._reader = self._connection.cursor()
        self._reading = threading.Lock()
        self._observers: list[tuple[Callable[[str], None], frozenset[str] | None]] = []  # and the kinds it wants
        self._run_observers: list[Callable[[int], None]] = []

    def _forget_old_runs(self) -> None:
        """Whole runs, the oldest first. The last ones of each source stay, and what the user asked to keep."""
        self._connection.execute(_OLD_RUNS, [_MOST_KEPT, _LAST_RUNS])
        with self._transaction():
            for table in ("fact_history", "runs"):
                self._connection.execute(f"delete from {table} where run in (select run from old_runs)")

    def close(self) -> None:
        with self._reading, self._lock:
            self._reader.close()
            self._connection.close()

    def replace(self, source: str, path: str, facts: list[Fact]) -> None:
        self.replace_files(source, {path: facts})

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
        self.replace_files(source, {path: facts_by_path.get(path, []) for path in sorted(old | set(facts_by_path))})

    def replace_files(self, source: str, facts_by_path: dict[str, list[Fact]]) -> None:
        """`replace` for several files, in one step: a query a file would take minutes for a big project's."""
        if not facts_by_path:
            return
        kinds = {path: {fact.kind for fact in facts} for path, facts in facts_by_path.items()}
        with self._lock, self._transaction():
            gone = self._connection.execute(
                "delete from facts where source = ? and path in (select unnest(?)) returning path, kind",
                [source, list(facts_by_path)],
            ).fetchall()
            self._insert("facts", _COLUMNS, [_row(fact) for facts in facts_by_path.values() for fact in facts])
        for path, kind in gone:
            kinds[path].add(kind)
        for callback, wanted in list(self._observers):
            for path in facts_by_path:
                if wanted is None or not wanted.isdisjoint(kinds[path]):
                    self._tell(callback, path)

    @staticmethod
    def _tell(callback: Callable[[str], None], path: str) -> None:
        try:
            callback(path)
        except Exception:
            _LOGGER.exception("facts observer failed")

    def clear(self, source: str) -> None:
        with self._lock:
            self._connection.execute("delete from facts where source = ?", [source])

    def record(
        self,
        source: str,
        facts: list[Fact],
        *,
        commit: str = "",
        complete: bool = True,
        ok: bool = True,
        seconds: float | None = None,
        at: datetime.datetime | None = None,
    ) -> int:
        """Keep these facts as one run of `source`, dated `at`, or now; returns the run's number.
        `complete`: the run covered everything it could (not one test, not only the changed files),
        so its totals compare with other complete runs."""
        with self._lock, self._transaction():
            run = self._next_run()
            self._insert("runs", RUN_COLUMNS, [
                (run, at or datetime.datetime.now(), source, commit, complete, ok, seconds)
            ])
            self._insert("fact_history", ("run", *_COLUMNS), [(run, *_row(fact)) for fact in facts])
        self._run_recorded(run)
        return run

    def snapshot(self, commit: str = "") -> int:
        """Keep a copy of every current fact as one run."""
        columns = ", ".join(_COLUMNS)
        with self._lock, self._transaction():
            run = self._next_run()
            self._insert("runs", RUN_COLUMNS, [
                (run, datetime.datetime.now(), "snapshot", commit, True, True, None)
            ])
            self._connection.execute(
                f"insert into fact_history (run, {columns}) select ?, {columns} from facts", [run]
            )
        self._run_recorded(run)
        return run

    def of(self, path: str, kind: str | None = None) -> list[Fact]:
        sql = f"select {', '.join(_COLUMNS)} from facts where path = ?"
        parameters = [path]
        if kind is not None:
            sql += " and kind = ?"
            parameters.append(kind)
        with self._reading:
            rows = self._reader.execute(sql, parameters).fetchall()
        return [_fact(row) for row in rows]

    def of_files(self, paths: Iterable[str], kind: str) -> dict[str, list[Fact]]:
        """Path -> its facts of `kind`, for each of `paths`."""
        found: dict[str, list[Fact]] = {path: [] for path in paths}
        if found:
            sql = f"select {', '.join(_COLUMNS)} from facts where kind = ? and path in (select unnest(?))"
            with self._reading:
                rows = self._reader.execute(sql, [kind, list(found)]).fetchall()
            for row in rows:
                found[row[1]].append(_fact(row))
        return found

    def all(self, kind: str) -> list[Fact]:
        with self._lock:
            sql = f"select {', '.join(_COLUMNS)} from facts where kind = ?"
            return [_fact(row) for row in self._connection.execute(sql, [kind]).fetchall()]

    def query(self, sql: str, parameters: dict | None = None) -> list[dict]:
        with self._lock:
            cursor = self._connection.execute(_checked(sql), parameters)
            if cursor.description is None:
                return []
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, map(_plain, row))) for row in cursor.fetchall()]

    def to_pandas(self, sql: str):
        with self._lock:
            return self._connection.execute(_checked(sql)).df()

    def observe(self, callback: Callable[[str], None], kinds: Iterable[str] | None = None) -> Callable[[], None]:
        """`callback(path)` when a file's facts are replaced, on the thread that did it; with `kinds`, only
        when some of those came or went."""
        observer = (callback, frozenset(kinds) if kinds is not None else None)
        self._observers.append(observer)

        def unsubscribe() -> None:
            if observer in self._observers:
                self._observers.remove(observer)

        return unsubscribe

    def observe_runs(self, callback: Callable[[int], None]) -> Callable[[], None]:
        """`callback(run)` after each run kept, on the thread that recorded it."""
        self._run_observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._run_observers:
                self._run_observers.remove(callback)

        return unsubscribe

    def _run_recorded(self, run: int) -> None:
        for callback in list(self._run_observers):
            try:
                callback(run)
            except Exception:
                _LOGGER.exception("facts run observer failed")

    @contextlib.contextmanager
    def _transaction(self):
        self._connection.execute("begin")
        try:
            yield
        except BaseException:
            self._connection.execute("rollback")
            raise
        self._connection.execute("commit")

    def _next_run(self) -> int:
        return self._connection.execute("select coalesce(max(run), 0) + 1 from runs").fetchone()[0]

    def _insert(self, table: str, columns: tuple[str, ...], rows: list[tuple]) -> None:
        if rows:  # a list a column: 60 times faster than a statement a row
            values = ", ".join("unnest(?)" for _ in columns)
            self._connection.execute(
                f"insert into {table} ({', '.join(columns)}) select {values}", [list(column) for column in zip(*rows)]
            )
