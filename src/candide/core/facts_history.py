"""Facts kept over time: each run (a build, a test run, a snapshot asked for) keeps a copy of its
facts with its date and commit. The `facts` table stays the latest state. The oldest runs go when a
project opens (`Facts._forget_old_runs`).

The views at the end are what queries and charts read."""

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
    """
    create or replace view file_churn as
    select path, cast(value as integer) as commits, cast(json_extract(data, '$.added') as integer) as added,
           cast(json_extract(data, '$.removed') as integer) as removed,
           cast(json_array_length(data, '$.authors') as integer) as authors,
           json_extract_string(data, '$.authors[0]') as mostly, json_extract_string(data, '$.last') as last
    from facts where kind = 'churn' order by commits desc, path
    """,
    """
    create or replace view notes as
    select path, start_line + 1 as line, json_extract_string(data, '$.word') as word, message as text
    from facts where kind = 'note' order by path, line
    """,
    """
    create or replace view hot_spots as
    with problems as (select path, count(*) as problems from facts where kind = 'diagnostic' group by path),
         noted as (select path, count(*) as notes from notes group by path)
    select path, commits * problems as score, commits, problems, coalesce(notes, 0) as notes, authors
    from file_churn join problems using (path) left join noted using (path) order by score desc, path
    """,
    """
    create or replace view function_sizes as
    select path, start_line + 1 as line, message as name, cast(value as integer) as lines,
           json_extract_string(data, '$.container') as container
    from facts where kind = 'function' order by lines desc, path, line
    """,
    """
    create or replace view binary_history as
    select run, taken, commit_id, path as program, fact_history.kind, message as name, cast(value as bigint) as bytes
    from fact_history join runs using (run) where fact_history.kind in ('binary', 'binary_function')
    """,
    """
    create or replace view binary_before as
    select kind, program, name, bytes as before from binary_history
    qualify row_number() over (partition by kind, program, name order by run desc) = 2
    """,
    """
    create or replace view program_sizes as
    select path as program, cast(value as bigint) as bytes, cast(value as bigint) - before as change,
           cast(json_extract(data, '$.functions') as integer) as functions
    from facts left join binary_before on binary_before.kind = 'binary' and binary_before.program = path
    where facts.kind = 'binary' order by bytes desc, program
    """,
    """
    create or replace view binary_functions as
    select message as name, cast(value as bigint) as bytes, cast(value as bigint) - before as change, path as program
    from facts left join binary_before on binary_before.kind = 'binary_function' and binary_before.program = path
         and binary_before.name = message
    where facts.kind = 'binary_function' order by bytes desc, name, program
    """,
    """
    create or replace view usage_history as
    select run, taken, message as name, value as memory_mb, cast(json_extract(data, '$.cpu_percent') as double) as cpu_percent,
           cast(json_extract(data, '$.disk_mb') as double) as disk_mb
    from fact_history join runs using (run) where kind = 'usage'
    """,
)
