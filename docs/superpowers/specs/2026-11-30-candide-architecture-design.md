# Candide architecture: a small core that features plug into

Status: approved by the user, 2026-11-30. Decided with the user in conversation; points marked *(Claude's call)*
were filled in by Claude and are open to correction.

## Intent

Candide is the user's own IDE, built on PRISM in Python, with AI agents as peers that co-edit
through PRISM's CRDT (ycpp). The user wants it modular from day one, so that features which come
much later fit in without the code turning into a mess. The features named so far:

- code browsing like Sourcetrail (a graph of symbols and who calls whom);
- performance annotations on the code, and VTune-like profiling;
- a compiler explorer (the assembly for a source line);
- test discovery and running, coverage;
- debugging, and browsing the data a program holds (arrays, tables) with PRISM's plot and table widgets;
- an embedded Jupyter kernel and console, later notebooks, over everything the IDE knows;
- AI agents using all of the above: as MCP tools, and doing their own analyses.

The reference project is the user's own daily kind: Meson with C++ and Python (nanobind bindings),
like PRISM, ycpp and SciQLopPlots.

## Goals

- A core of a few nouns that every feature builds on, and nothing else in the core.
- A feature is a plugin that adds providers (things that fill data) and views (things that show it).
  Plugins never call each other; they meet through the core's data.
- Every action is written once and reachable by the user, the Jupyter kernel and agents.
- Reuse standards wherever they exist instead of inventing protocols: LSP, DAP, tree-sitter, SCIP, MCP.
- Python decides what happens; PRISM's C++ does the heavy work (text buffer, layout, drawing, merging).

## Non-goals (for now)

- The browser target (Pyodide). It is wanted, but parked: PRISM's wasm build uses threads and stock
  Pyodide has none. The design only keeps it possible: integrations sit behind small interfaces, but
  only the desktop version of each is written. (The README states the aim; this document decides
  the scope.)
- Third-party plugin isolation. Plugins run in-process; an untrusted plugin can get its own process
  later if ever needed.
- Rich notebooks (HTML outputs, widgets). A console comes first, then `# %%` cell files run from the
  editor, then real notebooks.
- Debugging across Python and C++ in one session.

## Anti-goals

- A core that grows a special case per feature. If a feature needs the core to change, the change
  must be a new general capability other features could use too.
- Plugins reaching into each other's internals.
- Agents acting without the user seeing it: every agent edit is a reviewable tracked change and
  every agent command shows in an activity log.
- The weight of VS Code's extension host: no protocol between Candide's own Python parts.

## Constraints

- Python >= 3.11 on PRISM's Python binding (`prism-gui` on PyPI, imported as `prism`).
- PRISM's binding has gaps this work will hit: no tree selection callback, no CRDT bindings, no
  way yet to draw facts as marks from Python. Those get added in PRISM (C++ and binding) as needed.
- Desktop first (Linux, macOS; Windows when PRISM builds Windows wheels).
- *(Claude's call)* Candide is developed against a local PRISM build while the binding gaps get
  filled (the user owns both); a PRISM release and a bump of the `prism-gui` pin follow when a
  Candide release needs them. The PRISM work is planned in PRISM, not in Candide's plans.

## Approaches considered

1. **In-process plugins.** Python packages registered through entry points, calling core services
   directly. Simple, fast, debuggable; a buggy plugin can freeze the editor.
2. **Out-of-process extensions (VS Code's model).** Isolation and any language, but every API is
   serialised and asynchronous, big data is slow to move, and the core grows several times bigger.
3. **In-process plugins, plus standard protocols for the heavy tools.** As 1, but language servers,
   debuggers, profilers and compilers are separate programs anyway, driven over LSP, DAP and
   subprocesses; agents come in over MCP. Isolation where crashes really happen, without 2's cost.

**Chosen: 3.** The user picked it.

## The design

### The core: five nouns and a command registry

1. **Workspace.** The open folders, the file tree (watched; plugins subscribe to changes and never
   walk the disk themselves), the build system and its build folders. One build folder is active,
   and everything that depends on a build (compile flags, the built extension, tests) follows it.
2. **Documents.** Open files as PRISM text documents, bound to ycpp so peers (people and agents)
   co-edit them; agent edits are reviewed with PRISM's agent-fork review.
3. **Code model.** Symbols, references, types and call edges, across files and across languages
   (a Python name bound to a C++ class is an edge). Filled by providers; consumers query the model,
   never the tool behind it.
4. **Facts.** Data attached to code locations: a diagnostic, a coverage hit count, a profile cost,
   the assembly of a line, a test result. Stored in **DuckDB**: one embedded database, SQL to query,
   pandas in one call, persisted to a file per workspace so facts survive a restart.
5. **Panels.** The places a view can show up: **dock panels** (the user asked for docks: every panel,
   the editor included, is a PRISM dock panel the user moves, tabs and splits; the layout is saved
   per workspace), and marks in the editor (gutter numbers, colours, inline notes). Built on PRISM's
   `vb.dock` with a `dock_layout` field, and its text decorations.

Plus the **command registry**: every action a plugin offers is a typed Python function (pydantic
models for arguments and results), registered once and exposed three ways:

- the user: command palette, menus, shortcuts;
- the Jupyter kernel: plain Python functions;
- agents: MCP tools, their schemas generated from the signatures.

### A location

Facts and the code model share one way to name a place: a file path relative to the workspace, and
a range in it. *(Claude's call: ranges in lines and UTF-16 columns, LSP's convention, since most
providers speak LSP; a fact on a whole file or a symbol uses the file or the symbol's range.)*
Facts are tagged with the document version they were computed on, so a view can tell stale
facts from fresh ones after an edit. *(Claude's call: stale facts are dimmed, not moved; mapping
them through edits is left for later.)*

### Plugins

A plugin is a Python package with an entry point in the group `candide.plugins`. On start it
receives the core and registers what it brings:

- **providers**: fill the code model or the facts (a language server client, a coverage reader);
- **views**: panels and editor marks over the facts or the model;
- **commands**: in the registry;
- **language bundles** and **build system** support (below).

Candide's own features are plugins too, shipped in the same repository at first. *(Claude's call:
the user did not say whether other people will write plugins; entry points make that possible
later without a separate API.)*

### Languages

A language is a bundle, mostly data (a TOML file): file patterns, a tree-sitter grammar, the
language server command, the formatter, the debugger adapter, build and test commands. Code only
for real special cases. Three kinds of providers fill the code model:

- tree-sitter: fast local structure (outline, folding, symbols), no server. *(Claude's call:
  highlighting stays PRISM's own C++ highlighter; tree-sitter does not replace it.)*
  Later, for breadth: PRISM could read KDE's syntax definitions (about 300 languages as XML, Kate's
  themes as JSON) in its own C++, since KDE's engine needs Qt. They run line by line with a state per
  line, as PRISM's highlighter already does; a language bundle would then just name a definition.
- language servers: types, go-to-definition, diagnostics;
- indexers (SCIP, clangd's index): whole-project graphs, for Sourcetrail-like browsing.

### Build systems

A build system plugin is separate from languages. The first one is **Meson**:
`meson introspect` gives targets, options, tests and each target's sources; several build folders
can exist (debug, release, wasm) and one is active. It feeds the language providers: clangd gets
the active folder's `compile_commands.json`; the Python language server gets the built extension's
path (as `PYTHONPATH=builddir/python` does), so `import prism` resolves to the C++ just built.

A **bridge** provider reads binding files (nanobind first) and adds cross-language edges to the
code model.

### Tools

A tool is a **runner** (launches a command on the project: a local subprocess now, maybe a remote
machine later) plus a **parser** (turns its output into facts). Examples:

- compiler explorer: compile one file with `-S` and debug info, map assembly back to source lines;
- profiling: `perf` (with Python frame support) or `py-spy --native` for mixed stacks, VTune's CLI;
  samples become per-line costs in both languages;
- coverage: `coverage.py` and `meson coverage` (gcov/llvm-cov), hit counts per line;
- tests: discovery from `pytest --collect-only`, `meson test --list`, doctest; a tree of tests,
  results as facts at each test's location;
- compiler errors: diagnostics.

### Debugging

Over DAP: debugpy for Python, lldb-dap or gdb for C++. When stopped, a variable holding an array or
a table opens in PRISM's plot and table widgets.

### The kernel

An IPython kernel inside Candide, with the workspace, code model, facts and command registry loaded
as Python objects, so the user can ask what no single panel answers ("functions over 5% of the time
with no test hitting them" is a join of profile and coverage facts). A console panel first.

### Agents

Agents are peers. Two channels, never mixed: **the CRDT carries their edits, MCP carries their tool
calls.**

How an edit gets in, decided with the user: today's agents (Claude Code, opencode) edit files on disk
with their own tools and do not speak CRDT. So each agent works in **its own git worktree**; Candide
watches it, and every file the agent writes is turned into edits on that agent's fork of the shared
document (the minimal diff, as PRISM's text binding already writes). The user sees them live as
tracked changes while still typing in the original, and accepts or rejects them. This needs nothing
from the agent. Later, agents Candide runs itself (its own loop over a model API) can be CRDT peers
directly.

- their edits show as tracked changes, reviewed with PRISM's agent-fork review;
- the command registry is their toolbox, over MCP, with permissions per command: reading (facts,
  code model, coverage) is open; running builds, tests, profilers asks the user or follows a rule
  the user set;
- they query facts with read-only SQL through an MCP tool;
- for deeper analysis an agent gets its **own kernel**: a separate Python process with a read-only
  copy of the facts, so it cannot touch the user's session or files. Its analysis cells go into a
  shared notebook the user watches and can edit, so its conclusions come with the evidence.
  Running code in the user's own kernel is off for agents unless the user turns it on.
- every tool call shows in an activity log.

## Left to the builder

- The exact Python interfaces of the five core services and the plugin entry point, and the DuckDB
  schema for facts (one table with a kind column, or a table per kind).
- How views subscribe to facts and the code model (PRISM observers are the natural fit).
- The order of the first features. The design is the frame; the first plan should prove it with a
  thin slice: the Meson plugin, one language (Python), one fact kind shown as gutter marks, one
  command reachable from the palette, the kernel and MCP. **The user wants LSP early, to use Candide
  for real soon:** the slice's language provider is a language server client, its fact kind is the
  server's diagnostics, and go-to-definition, hover and completion follow right after. *(Claude's call: in
  that slice, Documents are plain PRISM documents behind the Documents interface; binding them to
  ycpp, and the agent-fork review, come in a later plan, once PRISM's binding has the CRDT.)*
