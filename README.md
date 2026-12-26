# Candide

A code editor built on [PRISM](https://github.com/PRISM-GUI/PRISM), where AI agents edit alongside
you as peers.

[Install](#install) · [What it does](#what-it-does-today) · [Manual](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/README.md) · [Releases](https://github.com/PRISM-GUI/candide/releases)

![Candide's own code: its files, one of them open, and the map of which part uses which](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/editor.png)

Candide is early, but it is used every day on its own code and on PRISM's.

## What it does today

**Agents you can check.** Claude Code, opencode and Mistral Vibe run side by side, each in your folder or in a git worktree
of its own. They get Candide's tools: build, tests, debugger, symbols, git. You read what they changed and keep or drop
each change. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/agents.md))

![The review of an agent's change: the removed lines, the new ones, and "Keep" and "Drop" above each change](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/review.png)

**The usual work.**

- **Languages:** Python, C, C++, Rust, Fortran, JavaScript, TypeScript and Go, from the language server to the debugger;
  Bash, LaTeX, YAML, TOML, JSON and CMake with less.
  ([which tools](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/languages.md))
- **Builds and tests:** Meson, CMake, Makefiles, Cargo, Go, npm and pytest, with their errors on the lines, coverage, profiles, and
  charts of how builds and tests change over time.
  ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/tests-and-runs.md))
- **Git and GitHub:** parts of a file staged, conflicts, history, issues, pull requests and their review, CI runs.
  ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/github.md))
- **Your habits:** the keys of VS Code or JetBrains, or your own Neovim editing the text.
  ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/settings.md))

**Seeing the code.** Who calls what, which folder uses which, the assembly of a function beside its source, Mermaid diagrams
whose boxes open the code. ([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/features.md#exploring-code))

**Science.** Jupyter notebooks are edited in place. CDF, HDF5, NetCDF, FITS, CSV and Parquet files open as tables and plots.
([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/features.md#pictures-and-data-files))

![A CDF file of the MMS mission: a spectrogram, a density and a velocity over the same time, above the list of the variables](https://raw.githubusercontent.com/PRISM-GUI/candide/main/docs/pictures/data.png)

**Hardware.** FPGA designs in VHDL, Verilog, Amaranth or Migen: simulate, read the waves, see the block diagram, load the
board. Firmware for STM32, ESP32, Raspberry Pi Pico and Arduino: build, load, read the serial port, debug.
([more](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/boards.md))

[What Candide does](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/features.md) goes through all of it, with
the keys.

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

A new feature is described in [docs/manual](https://github.com/PRISM-GUI/candide/blob/main/docs/manual/README.md); this page
only names it.

## License

MIT
