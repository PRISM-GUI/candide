# Meson in Candide: build folders, build and test, introspection, wraps, clangd

## Intent

The user wants to work on C++/Meson projects (PRISM first) from Candide, as a real IDE would:
set up build folders with machine files, build and test with errors landing in the editor, see
and change what Meson knows (targets, tests, options), manage wraps, and get C++ language
features. Today Candide can open such a project but not build it: the Meson plugin only finds build
folders and lists test names, and C++ files have syntax colours only.

Meson writes its introspection files (`<build>/meson-info/*.json`) for IDEs; the user wants them
used, not re-derived.

## Goals

1. Build folders: list the project's build folders, pick the active one, set up a new one with
   machine files (native and cross) chosen from disk or written from a template, see which machine
   files an existing folder uses.
2. Build and test: build all or one target, run all tests or one, output streamed into a Build
   panel; compiler errors and warnings become facts, so they show in Problems and as editor marks,
   and a click jumps to them.
3. Introspection: targets, tests (with the last run's results) and options of the active folder;
   options changed in place.
4. Wraps, first class: list, status, update, add from WrapDB, and guard the user's own wrap edits.
5. clangd for C++ files, on the active folder's `compile_commands.json`.

Delivered in that order (1+2, 3, 4, 5); each part is usable on its own.

## Non-goals (for now)

- Remote builds (Coder) and agent-driven builds in an agent's own worktree. **But keep the seam**
  (see Runner): the user wants both later.
- Other build systems (CMake, cargo) and a generic task runner (VS Code `tasks.json`-like).
- A terminal panel; a debugger.
- Editing `meson.build` structurally (adding a source to a target from the UI).

## Anti-goals

- The window freezing while Meson or ninja runs.
- A wrap update silently dropping the user's own lines (`diff_files`, `patch_directory`).
- Depending on Meson's internal Python API, or on a newer Meson than the user has.

## Constraints

- Python on PRISM (prism-gui ≥ 0.1.9); Linux and macOS; Meson and ninja found on `PATH` or in
  Candide's own environment.
- Facts are the one way diagnostics reach Problems and the editor (architecture spec).
- Every action is a command in the registry: palette, kernel and MCP get it for free.
- Plugins never walk the disk; build folders are skipped by the workspace watcher, so
  `meson-info/` is re-read explicitly (below).

## Approaches

- **A. The Meson plugin drives the `meson` command and reads `meson-info/`.** *(Chosen by the user.)*
  Setup, configure, compile, test and wrap actions run as `meson …` subprocesses; state comes from
  the introspection files. Uses only what Meson promises IDEs; works with the installed Meson.
- B. Import Meson's Python package in-process: internal API, changes between versions, a crash in
  Meson takes Candide down. Rejected.
- C. A generic task runner with output patterns: build-system agnostic but knows nothing of
  targets, tests, options, machine files or wraps. Rejected for now; maybe later for non-Meson
  projects.

## The design

### Runner: the seam for remote and agent builds

All commands run, and all build-folder files are read, through a runner:

- `run(argv, cwd, on_line) -> handle`: starts the command on a worker thread, calls `on_line` for
  each output line (stdout and stderr merged, in order), and the handle gives `cancel()` and the
  exit code when done.
- `read_text(path) -> str | None`.

The local runner is a subprocess. A later remote runner (sync + ssh) or an agent's worktree runner
replaces it without touching the rest. Paths in compiler output are mapped to workspace paths by
the runner (identity locally). This is the architecture spec's "tool = runner + parser".

One command at a time per build folder *(Claude's call)*: a new Build cancels a running compile or
test; `meson setup` and `meson configure` are never cancelled (a half-written folder is worse than
a wait), the next command waits for them.

**Commands block until done and return a result** *(Claude's call)*: exit code, duration, error and
warning counts, the failed tests. Every caller already runs commands off the UI thread (the
palette's worker, the kernel's thread, the MCP server), so blocking is fine there, and an agent
calling `meson.build` over MCP learns whether it passed. The output still streams to the Build panel
as it comes.

**Worker to UI thread**: the plugin hands lines and model changes to the logic thread through a
`post(callable)` the core offers plugins *(Claude's call: the window's own `_post` queue moves into
the core, so plugins use the same one)*; the Build panel appends lines in batches, one post per
batch of lines read, not one per line.

**Paths** in compiler output: ninja prints them relative to the build folder; a relative path is
resolved against the build folder, an absolute one kept; then made relative to the workspace when
inside it. A path outside the workspace (a system header) stays absolute: it shows in Problems and
opens read-only if it exists. The local runner's mapping is exactly this; a remote runner adds
its own prefix swap.

### The Meson model

A plain, immutable value per build folder, built from its `meson-info/` files:

- `intro-targets.json`: name, type, defined in, sources, outputs;
- `intro-tests.json`: name, suite, command;
- `intro-buildoptions.json`: name, section, type, value, choices, description;
- machine files: from `meson-private/cmd_line.txt` (`native_file`, `cross_file`) *(Claude's call:
  this file is Meson's record of the setup command; if it is missing, none are shown)*;
- last test results: `meson-logs/testlog.json` (one JSON object per line).

Re-read after every command the plugin runs (compile may reconfigure) and on start. Not watched.

### Build folders and machine files

- The Meson panel shows the build folders (any direct subfolder with `meson-info/`; the active one
  first, as today) and the active folder's machine files.
- `+` sets up a new folder: a name, a buildtype, native and cross files (picked with the file
  dialog, or written from a template into `.candide/machines/<name>.ini` and opened in the editor),
  extra `-D` options. Runs `meson setup <name> --native-file … --cross-file … -D…`.
- Switching the active folder updates everything that follows it (tests, options, clangd, the
  Python path, as today), through the existing `workspace.observe_build`. The chosen folder is
  saved in `.candide/` with the layout and restored on start *(Claude's call)*.
- The machine file template fills `[binaries]` with the compilers found by `shutil.which`
  (`cc`, `c++`, `ar`, `strip`, `pkg-config`): a PATH lookup, not a walk of the workspace.

### Build and test

- Commands `meson.build` (Ctrl+B), `meson.build_target`, `meson.test` (Ctrl+T unless taken),
  `meson.test_one`, `meson.reconfigure`, all on the active folder.
- Output streams into a **Build** panel, bottom area, next to Problems and Console; it shows the
  command line, the lines, and the result (exit code, time).
- A parser turns GCC/clang lines `file:line:col: error|warning|note: message` into facts
  (`kind="diagnostic"`, `source="meson.build"`, severity in `data`), paths relative to the build
  folder resolved to the workspace (see Paths). Each build replaces the previous build's facts:
  `facts.clear("meson.build")` then one `replace` per file, so Problems and the marks refresh
  through the existing observers. Test results use their own source, `meson.test`, so a test run
  never erases build errors and a build never erases test results. Notes attach to
  the diagnostic above them *(Claude's call)*. Linker errors with no file:line go to Problems with
  no location.
- Test results from `testlog.json` become facts at the test's location when Meson gives one, and
  marks in the Tests list (pass, fail, skip, time).

### Introspection panel (part 3)

In the Meson panel, under the build folder:

- **Options**: grouped by section; each edited with a widget for its type (boolean: checkbox,
  combo: choices, integer, string, array as text). A change runs `meson configure <dir> -Dname=value`
  and re-reads the model.
- **Targets**: name and type; "build" on one runs `meson compile -C <dir> <target>`; opening one
  lists its sources.
- **Tests**: name, suite, last result; "run" on one runs `meson test -C <dir> <name>`.

### Wraps (part 4)

A **Wraps** section, from `subprojects/*.wrap` (INI files, read with configparser):

- each wrap: name, kind (`wrap-file` WrapDB or other, `wrap-git`, local), version or revision,
  downloaded or not (its directory exists under `subprojects/`);
- status: `meson wrap status` marks the out-of-date ones;
- update: `meson wrap update <name>` (or all); git wraps: `meson subprojects update <name>`;
- add: search WrapDB (`meson wrap search`), then `meson wrap install <name>`;
- **guard**: a wrap file is compared before and after an update; keys that vanished
  (`diff_files`, `patch_directory`, anything the user added) are shown, and "restore" writes those
  keys back into the updated file (the new version's other values kept). It covers the `.wrap`
  file's keys only; `packagefiles/` is covered by the stale-copy check below. A wrap removed
  entirely is not guarded (Meson does not remove wraps on update);
- **stale copies**: when a file under `subprojects/packagefiles/<dir>` differs from its copy in the
  downloaded subproject, the wrap is flagged and `meson subprojects download --redownload <name>` is
  offered;
- clicking a wrap opens its `.wrap` file (INI colours).

### clangd (part 5)

A C++ language bundle (`languages/cpp.toml`: `*.c *.cc *.cpp *.cxx *.h *.hh *.hpp`) whose server is
`clangd --compile-commands-dir=<active folder>`, on the existing LSP client, restarted when the
active folder changes. Diagnostics, hover, completion and go-to-definition as for Python. Not
started when clangd is missing (one line in the status bar).

### Layout

The Meson panel goes in the right area (as `default_layout` already supports), the Build panel in
the bottom group. Saved layouts gain them as any new panel (they join the first group): bump the
layout version only if that looks wrong.

## Left to the builder

- Widgets per option type, and whether the option editor is a table or a form; PRISM gaps found on
  the way are fixed in PRISM (reproducer first), as before.
- How the Build panel shows long output (`MAX_LINES` as the console does).
- Machine file template contents (a `[binaries]` with the found compilers is a good start).
- Exact shortcut choices where Ctrl+T is taken. Shortcuts live where they do today: on the
  window's menu items (a Build menu: Build, Build Target…, Test, Run Test…, Reconfigure).
