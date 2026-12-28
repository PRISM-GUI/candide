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
| a chart of the Trends tab | `charts.toml` | [Tests, runs, profiles and trends](tests-and-runs.md) |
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

## An agent

Any program that speaks the [Agent Client Protocol](https://agentclientprotocol.com) can be one. `agents/mine.toml`:

```toml
title = "My agent"
command = ["my-agent", "--acp"]
install = "run `npm install -g my-agent`"
```

It is then in the list of New agent, with the same tools and the same review as the others.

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
The commands of a plugin run on a worker, never on the window's thread, so they may take their time. Only `core.post(call)` touches the window.

A plugin to share is a Python package with an entry point in the group `candide.plugins`, installed beside Candide:

```toml
[project.entry-points."candide.plugins"]
long_lines = "long_lines:activate"
```

All of Candide's own tools are plugins of this kind: [their code](../../src/candide/plugins) has an example for most needs.
