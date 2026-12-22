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

## Facts over time

Done 2026-12-22: each Meson build and test run is kept with its date and commit
(`core/facts_history.py`), and `facts.snapshot` keeps the current facts. The Trends tab charts them
(`charts.toml`, the user's own beside `settings.toml`): warnings, build and test times, compile time
per file, tests that got slower or fail now and then.

More facts, each one only a producer and a chart:
- Tests run with pytest (only Meson's are read today).
- Coverage per line (gcovr, coverage.py): shown in the editor gutter, and queried.
- Git churn and authors per file and line range; then hot spots: high churn with many problems.
- Size per function or symbol (from a map file, or the language server's symbols).
- TODO / FIXME notes.

More plots:
- Flame graphs and timelines: profiles (perf, py-spy, PRISM's own `prism-trace` dumps) and ninja's
  log as a timeline of compile jobs. PRISM's C++ plot has both kinds since 2026-12-09; its Python
  package only has lines, so the binding comes first.
- Histograms, and names on the axis instead of numbers: PRISM too.

Then the embedded Jupyter kernel and notebooks discussed earlier.

## Agent sessions

Done 2026-12-16: Claude Code and opencode side by side in the Agents panel, with Candide's tools
over MCP, a preamble, folder or worktree sessions, merge/discard and auto mode. Since 2026-12-22 a
past session can be continued: `.candide/agents.json` finds it, the agent replays it (`session/load`).

Left:
- File writes through the client (`fs/write_text_file`), when an agent uses them for open buffers.
- A lighter worktree core; today each worktree opens a full core.
- Agents starting sessions themselves.
- Completion in the middle of a prompt: PRISM's text field does not tell where its caret is.
- A new session starts with the agent's own default model; Candide does not remember the last choice.
- Tooltips on the option menus: `prism.menu(tooltip=)` is refused at run time (a PRISM bug).

## GitHub

Done 2026-12-22: clone from the start window, the GitHub panel with issue and pull request tabs, an issue to
an agent to a pull request (`docs/superpowers/specs/2026-12-22-github-design.md`).

Left, in order: reviewing a pull request in the review tabs, failed CI in the Problems panel, `#123` in the
agent prompt, releases. Smaller: the panel appears only after reopening a folder just trusted; "Into branch"
always starts as main.

## Settings and key bindings

Done 2026-12-22: `settings.toml` (theme, format on save, keys), the Settings window, presets for VS
Code and JetBrains, keys in the command palette.

Left:
- Chords (Ctrl+K Ctrl+C), and keys that only apply in one place: both need PRISM.
- The language servers' choice (`languages.toml`) moves into the settings.
- More settings as features need them: fonts, tab size, the formatter.

## A Neovim mode

Modal editing (normal, insert, visual), for people whose hands know Vim.
- First choice: embed a real Neovim (`nvim --embed`, its msgpack RPC), as VS Code's Neovim
  extension does: every motion, macro, register and the user's own config work, and Neovim
  owns the text while it is on. Needs `nvim` installed; the document stays in sync with
  Neovim's buffer through its change events.
- Fallback: a Vim keymap written in PRISM's editor (motions, operators, counts, visual mode,
  `:w`). Works without Neovim but is never complete.
- A status bar item shows the mode; the mode is per editor; toggled by a setting and a command.
