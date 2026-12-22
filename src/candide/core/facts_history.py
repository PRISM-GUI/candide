"""Facts kept over time: each run (a build, a test run, a snapshot asked for) keeps a copy of its
facts with its date and commit. The `facts` table stays the latest state; these tables only grow.

The views at the end are what queries and charts read."""

# simplify: nothing is ever pruned (1000 runs of 300 tests are 300 000 small rows). Drop the oldest
# runs here if a project's facts.duckdb gets too big.

RUN_COLUMNS = ("run", "taken", "source", "commit_id", "complete", "ok", "seconds")

SCHEMA = (
    """
    create table if not exists runs(
        run integer primary key, taken timestamp, source varchar, commit_id varchar,
        complete boolean, ok boolean, seconds double
    )
    """,
    """
    create table if not exists fact_history(
        run integer,
        kind varchar, path varchar,
        start_line integer, start_char integer,
        end_line integer, end_char integer,
        source varchar, version integer,
        message varchar, value double, data json
    )
    """,
    """
    create or replace view test_results as
    select run, taken, commit_id, complete, json_extract_string(data, '$.name') as name,
           message as result, value as seconds,
           message in ('FAIL', 'TIMEOUT', 'ERROR', 'UNEXPECTEDPASS') as failed
    from fact_history join runs using (run) where kind = 'test'
    """,
    """
    create or replace view compile_times as
    select run, taken, commit_id, path, value as seconds
    from fact_history join runs using (run) where kind = 'compile'
    """,
    """
    create or replace view diagnostic_history as
    select run, taken, commit_id, complete, path, start_line, message, fact_history.source,
           json_extract_string(data, '$.severity') as severity
    from fact_history join runs using (run) where kind = 'diagnostic'
    """,
)
