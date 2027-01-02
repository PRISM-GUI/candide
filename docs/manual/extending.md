# Extending Candide

Most of what Candide knows of a language, a board or a build system is in small TOML files, not in its code.
Yours go in its settings folder, beside `settings.toml`: `~/.config/candide` on Linux, `~/Library/Application Support/candide` on a Mac,
`%APPDATA%\candide` on Windows. They are read when a project opens, and one that cannot be used is named in the status bar, with why.

| To add | Write | Start from |
| --- | --- | --- |
| a language, its server, formatter or debugger | `languages/NAME.toml` | [Candide's own](../../src/candide/languages) |
| a build system | `builds/NAME.toml` | [Candide's own](../../src/candide/builds) |
| a version control | `versions/NAME.toml` | [Candide's own](../../src/candide/versions) |
| a microcontroller board | `boards/mcu/NAME.toml` | [Candide's own](../../src/candide/boards/mcu) |
| an FPGA board | `boards/NAME.toml` | [Candide's own](../../src/candide/boards) |
| an agent | `agents/NAME.toml` | [Candide's own](../../src/candide/agents) |
| a log format | `logs/NAME.toml` | [Candide's own](../../src/candide/logs) |
| a chart of the Trends tab | `charts.toml` | [Trends](tests-and-runs.md#trends) |
| anything else | `plugins/NAME.py` | [below](#a-plugin-in-python) |

A file with the name of one of Candide's takes its place: to change one, copy it and edit the copy.

A project never brings such a file. It can only name a board, so opening somebody's folder runs nothing new.

## A language

`languages/zig.toml`:

```toml
display = "Zig"
patterns = ["*.zig"]
run = ["zig", "run", "{path}"]      # what Run File does

[[servers]]
name = "zls"
command = ["zls"]

[[formatters]]
name = "zig fmt"
command = ["zig", "fmt", "--stdin"]
```

The colours come from the name, when KDE's editor has a definition for it.
The programs of your own languages start in a folder you trust only.

## A build system

`builds/scons.toml`, for example. A project that has one of `files` at its top is built with it:

```toml
title = "SCons"
files = ["SConstruct"]
unless = ["package.json"]                 # not when one of these is there too
program = "scons"                         # on your PATH; `wrapper = "gradlew"` names one that the project brings
install = "uv tool install scons"         # the command that gets it, or its page
about = "Builds SCons projects"

[commands]                                # what follows the program; only `build` has to be there
build = ["-j", "{jobs}"]
build_target = ["-j", "{jobs}", "{target}"]
clean = ["-c"]
test = ["test"]
test_one = ["test", "{test}"]
check = ["lint"]

[targets]                                 # what there is to build
command = ["--list"]                      # prints them, one match of `pattern` each
pattern = '^(?P<name>\S+)'
names = ["all"]                           # and those known without asking
runs = ["run", "{target}"]                # puts them in Run Target

[tests]                                   # what a run of the tests printed or wrote
pattern = '^(?P<result>ok|FAILED|skipped) (?P<name>.+)$'
passed = ["ok"]
skipped = ["skipped"]
junit = ["build/test-results/**/*.xml"]

[problems]                                # the lines of GCC, clang and the like are read without it
patterns = ['^(?P<file>[^:]+):(?P<line>\d+): (?P<severity>error|warning): (?P<message>.+)$']

[environment]
SCONSFLAGS = "--no-progress"
```

Everything but `title`, `files`, `program` and `build` may be left out: the menus and the panels show what the file gives.
The build then has what the others have: errors in Problems, the Tests panel, its times in Trends, the same commands for the agents.
Nothing runs in a folder you do not trust.

## A version control

`versions/mercurial.toml`, for example. A project that has `folder` at its top, or above it, gets a panel with its changes, the message
of the commit, the difference of each file and the history. Git keeps its own panel, and comes first where both are at the same place.

```toml
title = "Mercurial"
folder = ".hg"
program = "hg"
install = "https://www.mercurial-scm.org/downloads"
environment = { HGPLAIN = "+strictflags" }

[changes]                                 # the files that differ from the last commit
command = ["status", "-0", "."]
separator = "\u0000"                      # between two of them; a new line when it is not said
pattern = '(?P<letter>[MAR!?]) (?P<path>.+)'
letters = { "R" = "D" }                   # to Candide's: M changed, A added, D deleted, ? not followed, ! missing

[history]                                 # one commit a line; `author` and `date` may be left out
command = ["log", "-l", "{count}", "-T", '{node|short}\t{author|person}\t{date|isodate}\t{desc|firstline}\n']
pattern = '^(?P<commit>\S+)\t(?P<author>[^\t]*)\t(?P<date>[^\t]*)\t(?P<subject>.*)$'

[commands]                                # only `text` has to be there
text = ["cat", "-r", ".", "--", "relpath:{path}"]                   # prints the file as it was committed
commit = ["commit", "--message={message}", "--", "relpath:{paths}"]     # "{paths}" becomes one word for each file
add = ["add", "--", "relpath:{path}"]
discard = ["revert", "--no-backup", "--", "relpath:{path}"]
show = ["log", "-p", "--git", "-r", "{commit}"]
branch = ["branch"]
update = ["pull", "-u"]
send = ["push"]
```

The program must be able to print a file as it was committed: the bars beside the text and the differences are made from it.

## An agent

Any program that speaks the [Agent Client Protocol](https://agentclientprotocol.com) can be one. `agents/mine.toml`:

```toml
title = "My agent"
command = ["my-agent", "--acp"]
install = "run `npm install -g my-agent`"
```

When the agent does not show the tools of MCP servers to its model, `finds_tools` says in a few words how the model reaches them, as
[Vibe's](../../src/candide/agents/vibe.toml) does.

It is then in the list of New agent, with the same tools and the same review as the others. An adapter that runs another program,
which says the models, can be given the user's own when it is newer than its copy: `cli = ["VARIABLE", "program"]` names the variable the
adapter reads and the program, and `cli_version = ["npm package", "key"]` where the package.json of the adapter's copy says its version.

## A log format

A line with names in it. `logs/station.toml`:

```toml
title = "Our station"
lines = ["{time:iso} | {level} | {source:name} | {message}"]
examples = ["2027-01-01 16:03:21 | WARN | gauge.north | no reading for 12 s"]
```

- `{time}`, `{level}`, `{source}` and `{message}` are what Candide shows; only `{message}` has to be there. Any other name is a part to skip, as
  `{pid:number}`. A space stands for one or more.
- After the colon is how the part is written. Times: `iso`, `epoch`, `syslog`, `web`, `slashes`, `glog`, `clock`, `seconds` and `milliseconds` since a
  start. Others: `word` (when nothing is said), `name`, `number`, `text`, `quoted`, `ip`. They are all in
  [log_parts.toml](../../src/candide/log_parts.toml).
- Several `lines` may be given: the first that fits is used. A line that none fits belongs to the entry above it.
- `examples` are required, and the format must read them. When it does not, the page of a log says so, with the file and the reason.

What no part says is a regular expression of your own, and words of your own may be levels:

```toml
title = "Our old station"
lines = ["{time:stamp} {level:mark} {message}"]
examples = ["02.01.2027 16h03 !! no reading"]
levels = { error = ["!!"], warning = ["!"], info = ["."] }

[parts]
mark = '[!.]+'

[parts.stamp]
pattern = '\d\d\.\d\d\.\d{4} \d\dh\d\d'
time = "%d.%m.%Y %Hh%M"                   # as in Python's strptime
```

For JSON lines with keys of your own, `kind = "json"` and, in place of `lines`, the names of the keys:

```toml
title = "Our service"
kind = "json"
examples = ['{"when": "2027-01-01T16:03:21Z", "sev": "error", "what": "no answer"}']
keys = { time = ["when"], level = ["sev"], message = ["what"] }
```

## A plugin in Python

What needs code is a Python file in `plugins/`, with one function, `activate(core)`. This one is whole. It counts the long lines of a file,
marks them, and gives the agents the same command:

```python
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range

LONGEST = 100


def activate(core):
    @core.commands.command("long_lines.check")
    def check(path: str) -> str:
        """The lines of a file with more than 100 characters, marked in the editor."""
        lines = core.documents.open(path, lease=True).text.split("\n")
        core.documents.release(path)
        long = [number for number, line in enumerate(lines) if len(line) > LONGEST]
        core.facts.replace("long_lines", path, [_mark(path, number) for number in long])
        return f"{len(long)} long lines"


def _mark(path, number):
    line = Range(Position(number, LONGEST), Position(number, LONGEST + 1))
    return Fact("diagnostic", Location(path, line), "long_lines", None, "a long line", data={"severity": "note"})
```

- **`core.commands.command(name)`** adds a command: the action palette and the agents have it, and the function's annotations and first
  words say what it takes and does. With `mutating=True`, an agent asks before it runs it.
- **`core.facts.replace(source, path, facts)`** sets what is marked in a file. The Problems panel, the margins and the agents read it there.
- **`core.panels.add(name, title, build, area, icon)`** adds a panel; `build(vb)` is the `view` of a
  [PRISM](https://prism-gui.readthedocs.io/en/latest/integrations/python.html) model.
- **`core.tool_checks.append(checks)`** adds what File > Set Up Tools looks for.
- **`core.runner.run(argv, cwd, on_line)`** runs a program and gives each line it prints.

What `activate` returns, when it is a function, is called as the project closes.

A plugin for some projects only, as those with a certain file, writes `activate = ByFiles(wanted, start, files)` (`candide.core.by_files`).
`wanted(core)` says what the plugin is started for, or `None`. Candide asks it again when files appear, go or change (`files`: the names
of those whose text matters), starts the plugin with `start(core, found)`, and stops it, its commands and panels with it.
The commands of a plugin run on a worker, never on the window's thread, so they may take their time. Only `core.post(call)` touches the window.

A plugin to share is a Python package with an entry point in the group `candide.plugins`, installed beside Candide:

```toml
[project.entry-points."candide.plugins"]
long_lines = "long_lines:activate"
```

All of Candide's own tools are plugins of this kind: [their code](../../src/candide/plugins) has an example for most needs.
