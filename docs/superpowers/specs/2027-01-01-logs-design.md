# Logs: any format, counted, grouped and plotted

Asked by Alexis on 2027-01-01: "log files tools, like matching patterns, counting, distributions, plots, a bit like grafana and loki", for
"any logs", "easy to extend", with "presets or reusable components to support any log formats". After 0.0.15.

## What it is

A log opened in Candide is a table: each entry has a time, a level, a source, a message, and what else its format names. On that table, the same
for every format: a chart of the entries over time by level, a filter, the entries grouped by pattern, and the values inside a pattern as a plot.

Not a server: no collection, no alerts, no dashboards. Reading from Loki may come later, as one more source of lines.

## Approaches

1. **Formats as regular expressions, as lnav and Loki have them.** Everything can be said, but few people write one right.
2. **Formats as a line with named parts (chosen).** `{time:iso} {level} {source}: {message}`. The parts (`iso`, `ip`, `number`...) are the reusable
   components, in a file of their own; a format can add its own parts, which are regular expressions, for what they do not say.
3. **Guessing all of it from the lines.** Nothing to write, but it is wrong in silence. Kept for one thing only: which format a file has.

## A format

`logs/NAME.toml`, ours in the package, the user's in the settings folder, as languages and boards are (`core/extensions.py`). One with the name
of ours takes its place. Each has `examples`, and a format that does not read its own examples is refused, with the line that fails.

- `kind = "line"` (the default): `lines`, one or more such lines, the first that fits is used. A space stands for any number of them.
- `kind = "json"` or `"logfmt"`: `[keys]` says under which names the time, the level, the source and the message may be.
- `[levels]`: the format's own words for error, warning, info and debug. The usual ones are known.

An entry may have more lines than one (a traceback): a line that the format does not read belongs to the entry above it.

## Parts of the work

1. `core/log_format.py`: the formats and the parts, pure. `core/log_file.py`: a file read with one by DuckDB, whose regular expressions take a time
   in proportion to the text whatever the expression is. The format is found by trying all on the first lines.
2. The page: chart, filter, entries, patterns; a click goes to the line. `log.*` commands, which agents have too.
3. Values of a pattern: plot over time, distribution, percentiles.
4. Live: a file that grows, the output of a run, a serial port, a CI run.

## Measured

A million lines, 82 MB, on Coder: read in 0.7 s, taken apart in 1.1 s, grouped by pattern in 0.6 s, filtered in 0.05 s.
