# Candide, an IDE where AI agents work beside you

An open source IDE for Python, C++ and more, built on [PRISM](https://github.com/PRISM-GUI/PRISM). AI agents edit
alongside you as peers.

[Install](#install) · [What it does](#what-it-does-today) · [Manual](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/README.md) · [Releases](https://github.com/PRISM-GUI/candide/releases)

![Candide with a small Python project: its files on the left, the code in the middle, the tests below, all passed, and on the right an agent that corrected a mistake and ran them](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/overview.png)

Candide is a desktop program for Linux, macOS and Windows. It edits, builds, runs, tests and debugs your projects. AI agents, if you
want them, work in the same window, and you see and decide what they change.

It is early, but it is used every day on its own code and on PRISM's. Much of it was tried on Linux only.

## What it does today

### Write code

Completion, errors as you type, renaming and quick fixes, for Python, C, C++, Rust, Fortran, JavaScript, TypeScript, Go and
[more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/languages.md). Use the keys of VS Code or JetBrains, or your own Neovim. ([editing](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/editing.md), [keys](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/settings.md))

![A list of completions under the caret in a C++ file, with what the chosen one is](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/editing-completion.png)

### Build, and read the errors on their lines

Meson, CMake, Makefiles, SCons, just, Zig, Cargo, Go, npm and uv, from one Build menu. When a library, a compiler or a Python
environment is missing, Candide says which and offers to get it. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/building.md))

![A failed build: the wrong name is underlined in the code, and the Problems panel says what was meant](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/building-error.png)

### Run the tests

Each test has a row, with its last result. Tick a box to see which lines the tests ran. When a test breaks, Candide can find the commit
that broke it. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/tests-and-runs.md))

![The Tests panel: one test failed, nine passed, and in the code green line numbers for the lines the tests ran](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/tests-coverage.png)

### Find what goes wrong

Stop a program on a line and read its values beside the code. See a list or an array as a table with its plot. Find memory errors
too. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/debugging.md))

![A program paused on a line: the values beside the code, and below, who called it and its variables](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/debugging-stop.png)

### See where the time goes

A profile shows each function as wide as the time it took. Charts show how builds and tests change over the weeks.
([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/tests-and-runs.md#profiles))

![A profile: a graph of the functions, and a table of them with their time](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/profile-flame.png)

### Work with agents, and check them

Claude Code, opencode and Mistral Vibe, side by side, each in your folder or in a copy of its own (a git worktree). They can use
Candide's build, tests, debugger and git. You keep or drop each change. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/agents.md))

![The review of an agent's change: the old line in red, the new one in blue, with Keep and Drop above](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/agents-review.png)

*The agent in these pictures is a small program written for them, so that they can be taken again. No model is behind it.*

### Git and GitHub

Commit a part of a file, solve conflicts, read the history. Issues, pull requests and their review, CI runs and releases are there
too. Mercurial and Subversion have their changes, differences and commits. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/github.md))

![The Git panel: the history as a graph of two branches, and the chosen commit with its file](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/git-history.png)

### Find your way in the code

Who calls a function, which file uses which, what the compiler makes of a function, and what a library changed since its last
release. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/exploring.md))

![The symbol graph: main calls spend_day, which calls four functions](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/exploring-symbol-graph.png)

### Work with data

Jupyter notebooks are edited in place, and a Python script can run part by part. CSV, Parquet, CDF, HDF5, NetCDF and FITS files open as
tables and plots, a LaTeX paper beside its PDF. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/data-and-notebooks.md))

![A Python script in two cells, and beside it their results: two numbers, and a plot of the temperature over a year](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/data-cells.png)

### Program boards

Firmware for STM32, ESP32, Raspberry Pi Pico and Arduino: build, load, read the serial port, debug. MicroPython runs on the board from the
editor. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/microcontrollers.md)) FPGA designs in VHDL, Verilog, Amaranth or Migen: simulate, read the waves, see the block diagram,
load the board. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/fpga.md))

### Make it yours

A language, a board, a build system, a version control or an agent is a small TOML file in your settings folder. What needs more is one
Python file. ([how](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/extending.md))

[What Candide does](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/features.md) goes through all of it in a page.

## Install

**Download the app** from the [releases page](https://github.com/PRISM-GUI/candide/releases). Each one carries its own Python
and everything Candide needs.

| System | File | First start |
| --- | --- | --- |
| Linux, x86_64 | `Candide-x86_64.AppImage` | `chmod +x Candide-x86_64.AppImage`, then run it |
| macOS 26 and later, Apple Silicon | `Candide-arm64.dmg` | drag Candide to Applications, then right-click it and choose Open: it is not signed yet |
| Windows, x64 | `Candide-x86_64-setup.exe` | it installs for you alone; SmartScreen warns, as it is not signed yet: More info, then Run anyway |

**Or install the Python package**, on any of them:

```sh
uv tool install candide      # or: pip install candide
candide ~/my/project
```

`candide` alone opens a window to choose the folder. `candide --manager` is one window for the agents of
[several projects](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/agents.md#several-projects-at-once), and
`candide --background FOLDER` works
[without a window](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/agents.md#a-project-in-the-background).

This page describes the `main` branch: the last release can have a little less.

## What it aims to be

- **Agents are peers.** An agent edits the same shared document as you, through
  [ycpp](https://github.com/PRISM-GUI/ycpp), PRISM's Yjs-compatible CRDT, and you both keep typing meanwhile.
- **Co-editing.** People join the same document over the same protocol, and any Yjs client can too.
- **Desktop and browser.** The same app, native and in a web page through Pyodide. Every integration (language servers, git,
  agents) sits behind a small interface that a browser version can fill.
- **Useful features, kept simple.** Python decides what happens; PRISM's C++ does the heavy work (the text buffer, layout,
  drawing, merging). Language servers, git and AI SDKs come from existing packages instead of being rewritten.

## The name

> *Il faut cultiver notre jardin.* -- Voltaire, *Candide*

The IDE is in the word: cand-IDE. In Voltaire's novel, Candide is the optimist who is taught that all is for the best in the
best of all possible worlds. An AI agent reporting that everything went well is that kind of optimism, so Candide shows you
exactly what the agent changed, and you decide. The book ends with "we must tend our garden": your code is your garden.

## Work on Candide

Against a local PRISM build: `pip install -e . --no-deps`, then run with
`PYTHONPATH=/path/to/PRISM/builddir/python`. Tests: `python -m pytest`.

The app bundles are built by `packaging/appimage/build.sh`, `packaging/macos/make_dmg.sh` and
`packaging/windows/make_installer.sh` (the `bundles` workflow runs them on every version tag).

[AGENTS.md](https://github.com/PRISM-GUI/candide/blob/main/AGENTS.md) says where things are and what a review checks. A new feature is described in [docs/manual](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/README.md); this page
only names it.

## License

MIT
