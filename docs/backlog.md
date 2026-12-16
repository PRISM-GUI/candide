# Backlog

Ideas the user asked to keep, not yet designed. Each needs a short design before it is built.

## Soon: KDE syntax highlighting

Highlight with KDE's syntax definitions (the KSyntaxHighlighting XML files, MIT licensed, about 300
languages) instead of the few built-in highlighters.

- Mostly a PRISM piece: the highlighter lives in PRISM's text stack (`doc/design/text-stack.md`).
  PRISM loads a definition (contexts, rules, keyword lists, includes between definitions) and
  highlights incrementally, line by line, keeping each line's end state.
- Ship the definitions with PRISM, or load them from a folder, so a new language needs no code.
- Candide picks the definition from the file's extension and MIME type in each definition's
  header. A language plugin's `highlight` setting keeps working as an override.
- Map KDE's default styles (Keyword, String, Comment, ...) onto the theme's colors.

## Project templates with Copier

Done 2026-12-08: "File > New Project…" with PRISM's C++ and Python app templates, online templates,
the Copier questions as a form, and the command `project.new`.

Left:
- "Update from Template" runs `copier update` and shows conflicts like any other change in the
  Changes panel. The command `project.update` does the same for agents.
- Templates for a plain Meson C/C++ library or program, and for a Python package.

## More real uses of the facts, and analyses on them

Facts today: diagnostics (language servers, compilers) and test results, replaced per source.

More facts:
- Build times per target and per file (`value`), from Meson's logs.
- Test durations, and results kept across runs, to find slow and flaky tests.
- Coverage per line (gcovr, coverage.py): shown in the editor gutter, and queried.
- Git churn and authors per file and line range.
- Size per function or symbol (from a map file, or the language server's symbols).
- TODO / FIXME notes.

Keep history: snapshots of the facts (the user, 2026-12-03). Today a source's facts are replaced,
so only the latest exist. Add a time dimension: each batch carries a snapshot id and a time (and
the git commit it was taken on), kept rather than overwritten. Snapshots are taken on every build
and test run, and on demand ("Snapshot Facts"). Then any fact can be followed over time: run time
of a test, a function's complexity, build warnings per file, coverage. Plots of that evolution are
the first use (see below). The latest snapshot stays what the editor and Problems show.

Analyses (queries the user runs or keeps):
- Warnings per file and their trend over builds.
- Hot spots: files with high churn and many diagnostics, or low coverage.
- Tests that got slower, tests that fail now and then.
- Files whose build time grew.

Plots of the facts, drawn with PRISM's plot widget:
- Histograms: build time per file, test durations, diagnostics per file, function sizes.
- Lines over runs: warnings, build time, coverage, test count.
- Flame graphs and timelines for performance work: profiles (perf, py-spy, PRISM's own
  `prism-trace` dumps) and build steps (ninja's log as a timeline of compile jobs). Zoom, search
  a function, click a frame to open its source. PRISM's plot widget likely needs two new kinds
  (stacked spans for a flame graph, lanes of spans for a timeline): a PRISM piece first.
- A plot opens from a query (the console, or a kept query) as a panel, and updates when its facts
  change.

Where to run them: the Python console already reaches the facts (DuckDB). Next steps: kept
queries shown as panels (a table, or a PRISM plot), and the embedded Jupyter kernel and notebooks
discussed earlier.

## Agent sessions

Done 2026-12-16: Claude Code and opencode side by side in the Agents panel, with Candide's tools
over MCP, a preamble, folder or worktree sessions, merge/discard and auto mode.

Left:
- Session resume via `session/load`, keeping transcripts across restarts.
- File writes through the client (`fs/write_text_file`), when an agent uses them for open buffers.
- A lighter worktree core; today each worktree opens a full core.
- Agents starting sessions themselves.

## A settings system

Today Candide keeps only small, separate files (trusted folders, the chosen language servers).
- One settings model (Pydantic), saved in the user settings folder, with a project layer on top
  (a project's `.candide/settings.toml` overrides the user's).
- A "Settings" panel generated from the model (PRISM's reflected forms), with search.
- Every feature reads it: language servers per language, formatter, theme, key bindings (below),
  the Neovim mode. Changes apply live, through one change signal.
- The language-server choice file (`languages.toml`) moves into it.

## Key bindings

- Every command can have a shortcut, and the user can change them: a "Keyboard Shortcuts" panel
  listing commands, their keys and conflicts, with search; saved in the settings.
- Presets to start from: Candide's own, VS Code, JetBrains.
- Chords (two-step keys like Ctrl+K Ctrl+C), and keys that only apply in one place (the editor,
  a tree, a panel).
- The command palette shows each command's keys.

## A Neovim mode

Modal editing (normal, insert, visual), for people whose hands know Vim.
- First choice: embed a real Neovim (`nvim --embed`, its msgpack RPC), as VS Code's Neovim
  extension does: every motion, macro, register and the user's own config work, and Neovim
  owns the text while it is on. Needs `nvim` installed; the document stays in sync with
  Neovim's buffer through its change events.
- Fallback: a Vim keymap written in PRISM's editor (motions, operators, counts, visual mode,
  `:w`). Works without Neovim but is never complete.
- A status bar item shows the mode; the mode is per editor; toggled by a setting and a command.
- Agent sessions: the transcript doesn't follow new text (needs PRISM text_view(follow_tail)); facts.query can read any file through DuckDB (read_text/read_csv), without approval — disable external access on that path; the Claude adapter's first install blocks the command worker; Windows: terminating node.exe may orphan the adapter's claude child.
