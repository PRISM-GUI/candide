# Backlog

New features and ideas. What is built but unfinished or wrong is in `unfinished.md`, and is fixed first.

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

## Speasy's README, shown right

Asked by the user, 2026-12-23. `speasy/README.md` shown in Candide's Markdown preview should look as it does on GitHub. It has what
a real README has and ours has not: a centred logo (an SVG, `<img width>` in an `<h1>`), a row of linked badges in one `<p>`,
long `<!--[[[cog … ]]]-->` comments holding code fences that must not show, pictures on the web, `console` blocks,
and program output directly after a fence. Keep a copy as a test page.

## Module map: other views

Asked by the user, 2026-12-23, from Speasy's map, which was a tangle. Done the same night: circles cut at their lightest links,
implied links thin and faint, circles in red, a click shows one box's links. Left:
- A matrix: the folders as rows and as columns, how much one uses the other in the cell. In the map's order, everything on the wrong
  side of the diagonal closes a circle. It stays readable where a drawing does not (30 folders that all know each other).
- Hide what is outside the folder (tests, docs), and top to bottom as a choice in the map's right-click menu.
- The map in a tab of its own: at the bottom of the window it is small.

## Project templates with Copier

Done 2026-12-08: "File > New Project…" with PRISM's C++ and Python app templates, online templates,
the Copier questions as a form, and the command `project.new`.

Left:
- "Update from Template" runs `copier update` and shows conflicts like any other change in the
  Changes tab. The command `project.update` does the same for agents.
- Templates for a plain Meson C/C++ library or program, and for a Python package.

## CMake

Done 2026-12-23: folders, options, targets, tests (ctest) and configure presets, in the panels Meson
uses (`plugins/cmake.py` over `plugins/build_plugin.py`). With both files in a project, Meson builds it.

Left:
- Line coverage (gcov) as with Meson.
- Multi-config generators (Ninja Multi-Config, Visual Studio): the first configuration is used.
- Build and test presets; FetchContent dependencies, as the Wraps tab does for Meson.

## Offering help at the right moment

Asked by the user, 2026-12-24: Candide should see what is missing or went wrong, and offer the next step, instead of waiting to be asked.

- A Python project without an environment: offer to create it (the section below).
- A build, a test run or a program fails: "Ask an agent", with the command, its errors, the files they name and what changed since the
  last run that worked. The user reads and edits the prompt before it is sent. Already there for a failed CI run and an issue.
- A tool is missing or not set up: say which feature needs it, and offer to install it or to run its login in a terminal. For git, `gh`
  (missing, or logged out), uv, Meson, CMake, Ninja, a compiler, clangd, a debugger, Herdr, and the agents (Claude Code, opencode, Vibe:
  installed, logged in, a model chosen).
- A "Set up" page, from the start window and the Help of the menus: each tool, its state, one button to fix it. The same checks as above.
- A first start: a few steps, each to be skipped (theme, keys of which editor, agents, a folder to open).
- A project just opened: what Candide recognised (Meson, CMake, Python, tests, GitHub) and what is left to do, a build folder say.

How it should behave: one line where the thing happened, not a window over the work; never twice for the same thing once refused ("Not
for this project", "Never"); nothing is installed or sent without a click, and the exact command is shown first; nothing runs in a folder
that is not trusted. One place for all of it: a list of checks (what is needed, how to see it, how to fix it) that plugins can add to.

## Python environments, with uv

Asked by the user, 2026-12-24. Today Candide uses a virtual environment only if one is already in the project's folder
(`Workspace`, by its `pyvenv.cfg`). Without one it silently runs on its own Python, so imports, tests and the debugger are wrong.

- A Python project (`pyproject.toml`, `uv.lock`, `requirements.txt`) with no environment: offer to create it, once, without blocking.
  With uv: `uv sync` when uv manages the project, else `uv venv` and an install of the project, editable, with its extras
  or groups to choose from. Without uv: `python -m venv` and pip, or offer to get uv (a bundled Candide has its own).
- The output streams in the Output panel. The language server, tests, runs, debugger and terminals then use the new environment without a restart.
- The status bar shows the environment and its Python version; a click picks another one, or another Python version (`uv python list`).
- A panel or menu for packages: list, outdated, add, remove (`uv add`, `uv remove`), `uv lock`, and a sign when the lock file or the
  environment is behind `pyproject.toml`.
- Scripts with inline dependencies (PEP 723) run through `uv run`.
- Commands for agents, so that they use the project's environment rather than make their own.
- Installing runs the project's build code: only in a trusted folder, and never without being asked.

## Facts over time

Done 2026-12-22: each Meson build and test run is kept with its date and commit
(`core/facts_history.py`), and `facts.snapshot` keeps the current facts. The Trends tab charts them
(`charts.toml`, the user's own beside `settings.toml`): warnings, build and test times, compile time
per file, tests that got slower or fail now and then.

More facts, each one only a producer and a chart:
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
- Done 2026-12-23: a session can start *workers*, here or in another trusted project (`agents.*`,
  `docs/superpowers/specs/2026-12-23-manager-agent-design.md`); the "+" popup has a Project choice too.
  Left: Keep/Drop review of a worker of another project from this window; workers on other machines.
- Tooltips on the option menus: `prism.menu(tooltip=)` is refused at run time (a PRISM bug).

## GitHub

Done 2026-12-22: clone from the start window, the GitHub panel with issue and pull request tabs, an issue to
an agent to a pull request (`docs/superpowers/specs/2026-12-22-github-design.md`).

Pull request review, failed CI runs, `#123` in the agent prompt and releases: done the same day.

## Settings and key bindings

Done 2026-12-22: `settings.toml` (theme, format on save, keys), the Settings window, presets for VS
Code and JetBrains, keys in the command palette.

Left:
- Keys that only apply in one place: needs PRISM. (Two keys in a row, Ctrl+K Ctrl+S: done 2026-12-22.)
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

## A Herdr client

Asked 2026-12-22. Herdr 2 splits off its core: [herdr-core](https://github.com/herdrdev/herdr-core) (`hc`, Apache
2.0, Linux, macOS, Windows) is a daemon that keeps terminals and agents alive and draws nothing; anyone can
write a client. One JSON-RPC message a line, on a Unix socket or a named pipe, and over ssh with `hc connect`.

What it adds to the Agents panel (ACP): an agent goes on when Candide closes; any terminal agent works, not
only those that speak ACP; agents on another machine. What it does not have: messages, diffs and permission
questions as data, so the Agents panel stays, and both show in one list.

Done: the terminal (2026-12-22), and the Herdr panel (2026-12-23,
`docs/superpowers/specs/2026-12-23-herdr-client-design.md`): machines, terminals and their status, opened in
tabs, started with a task.

Left: a failed test, an issue or a selection sent to a running agent; a real ACP agent over ssh, which would
bring questions, diffs and the Keep/Drop review to other machines.

Keep in mind: core is a preview (0.x, "the API only grows"); a status is only known for programs that
report it (OSC 7501); its trust model (`docs/security.md`), since a client can type in any terminal. Herdr
0.9's socket is another protocol: do not build on it.
- A manager window above several projects: `docs/superpowers/specs/2026-12-23-manager-window-design.md` (approved 2026-12-23). Done 2026-12-23. Left: the manager agent's model and effort are those last chosen for that agent in a project; its past conversations cannot be chosen; a run with a real agent, on macOS and on Windows.
- CPU and memory monitor (user, 2026-12-23), done the same day: the Monitor panel (each program with its children, curves, peaks, Stop),
  `monitor.programs` and `monitor.history` for agents, a notification for too much memory or a core kept busy. Left: the limits in the
  Settings window (only in the file today), the peaks kept over days with the other facts, disk and network.
- Reviewing a PR or a patch with an agent (user, 2026-12-23; being built, steps in
  `superpowers/specs/2026-12-23-review-with-an-agent-design.md`). In the user's words: "looking file per file at the diff (a nice clean diff
  view is mandatory) and the agent highlighting parts that he wants me to focus with comments and being able to respond inside those
  comments and dialog with the agent". The agent annotates while the user reads. First sketch, to design with the user:
  - Left, the files of the change, in the order the agent suggests to read them, each with its open comments and a "seen" mark.
  - Centre, one file's diff, in place or side by side, unchanged parts folded, words that changed marked within a line.
  - The agent's comments sit under their lines as threads: what to look at and why, how serious. The user answers in the thread, asks
    ("why?", "show who calls this", "fix it"), or starts one on lines they select. Keys for next comment and next file.
  - Agent tools: `review.files`, `review.comment(file, lines, text)`, `review.reply`, `review.resolve`; it is woken by an answer.
  - In the end: the threads the user picked go to GitHub as one review, or to an agent as work to do; the rest stays here.
  - The same for a local branch, uncommitted changes, or what another agent did in its worktree.
  There already: the PR's files and comments (`ui/review_window.py`), Keep/Drop with removed lines shown in the editor, agent sessions.
  PRISM lacks: a widget inside a text view between two lines (a thread one can type in), and a side by side view that scrolls together.
- Git timeline (user, 2026-12-23), done the same day: the Git panel's History tab (lanes, branches and tags, search, the chosen commit's files, check
  out, new branch, ask an agent, one file's history). Left: the history of a selection, comparing two commits,
  a bar over time to jump to a date.

## Diagrams of algorithms

From an agent that documented a cache's algorithm with `diagram.show` (added by the user, 2026-12-23):
`docs/feedback/2026-12-23-diagrams-of-algorithms.md`. Its 29-box diagram, in the appendix, is the test case.
All done: shapes, calls the checker cannot see, plain words, long labels, and the layout (a direction for each
subgraph, longer arrows and `~~~` for the ranks).

## FPGA and microcontrollers

Idea of 2026-12-23 (user). All of it as plugins, each with a good first-run experience and project templates.

- FPGA: LiteX and Amaranth projects; the tools from YosysHQ's
  [oss-cad-suite-build](https://github.com/YosysHQ/oss-cad-suite-build); simulation; flashing a board; and so on.
- Microcontrollers: Arduino, ESP32 and others.
- First run: the plugin finds what is missing (toolchain, board support) and offers to install it, then a template
  gives a project that builds and flashes at once.

To design with the user first. Questions to start from (mine, not decided):
- Which board and flow first, to have one path that works from New Project to a blinking LED?
- What the parts share: a target board, build, flash, a serial monitor (PRISM's `io` module has serial ports), a
  debugger. One "board" idea in the core, with plugins filling it in, or each plugin on its own?
- Waveforms of a simulation: PRISM's plots, or an outside viewer?
- What New Project's Copier templates lack for it, and how third parties would ship such a plugin.
