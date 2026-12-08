# Candide

A code editor built on [PRISM](https://github.com/PRISM-GUI/PRISM), where AI agents edit alongside
you as peers.

> *Il faut cultiver notre jardin.* -- Voltaire, *Candide*

## The name

The IDE is in the word: cand-IDE. In Voltaire's novel, Candide is the optimist who is taught that
all is for the best in the best of all possible worlds. An AI agent reporting that everything went
well is that kind of optimism, so Candide shows you exactly what the agent changed, and you decide.
The book ends with "we must tend our garden": your code is your garden.

## What it aims to be

- **Agents are peers.** An agent edits the same shared document as you, through
  [ycpp](https://github.com/PRISM-GUI/ycpp), PRISM's Yjs-compatible CRDT. Its edits show as
  tracked changes you accept or reject, and you both keep typing meanwhile.
- **Co-editing.** People join the same document over the same protocol, and any Yjs client can too.
- **Desktop and browser.** The same app runs natively and in a web page through Pyodide. Every
  integration (language servers, git, agents) sits behind a small interface with a desktop and a
  browser version; peers meet over the network either way.
- **Useful features, kept simple.** Python decides what happens; PRISM's C++ does the heavy work
  (the text buffer, layout, drawing, merging). Language servers, git, tree-sitter and AI SDKs come
  from Python packages instead of being rewritten.

## Status

Early, usable on its own code and PRISM's: `candide [FOLDER|FILE]` opens a folder with its file
tree, files in movable tabs, Go to File, a command palette, find in files and a Python console.
Meson projects build and test from the Build menu, with errors listed in Problems.

Languages: Python through basedpyright (a dependency), C and C++ through clangd with the active
build folder's `compile_commands.json`. Python also has ty, pyright and pylsp: run "Choose Language
Server…" from the command palette on a Python file to switch.

A server that is missing is installed on request. "Install Language Server" installs the file's
chosen server, and picking a missing one in "Choose Language Server…" installs it first. Candide
puts it in its own tools environment (`$XDG_DATA_HOME/candide/tools`, by default
`~/.local/share/candide/tools`; `~/Library/Application Support/candide/tools` on macOS,
`%LOCALAPPDATA%\candide\tools` on Windows), so nothing is installed into your system or your
project. A server found on the PATH is used when the tools environment does not have it.
"Update Language Servers" upgrades the installed ones and restarts the running ones that changed.

## New Project

"File > New Project…" and the "New Project…" button on the Start panel make a project from a template.
Candide uses Copier for this.

The list holds two PRISM templates: a C++ app and a Python app. They come with the `prism-gui` package.
It also lists the online templates you used before. Another template goes in the field below:
a git URL, `gh:owner/repo`, `gl:owner/repo` or a local folder.

Candide then shows the template's questions as a form, with the destination folder first.
The destination must not exist or be empty. The new project opens in a new window.
Until you trust a template, its form shows plain values; Copier fills in the rest.

A template can run commands on your computer. Candide asks before it runs one.
Only a shipped template, or one you trusted, makes the new folder a trusted folder.

The command `project.new(template, destination, answers)` does the same without the window.
It never trusts anything.

## Run it

```sh
pip install candide      # or: uv tool install candide
candide hello.py
```

PRISM comes as a dependency (`prism-gui` on PyPI, wheels for Linux and macOS). To work on Candide
against a local PRISM build instead: `pip install -e . --no-deps`, then run with
`PYTHONPATH=/path/to/PRISM/builddir/python`. Tests: `python -m pytest`.

## License

MIT
