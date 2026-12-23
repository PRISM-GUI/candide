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

## CMake

Done 2026-12-23: folders, options, targets, tests (ctest) and configure presets, in the panels Meson
uses (`plugins/cmake.py` over `plugins/build_plugin.py`). With both files in a project, Meson builds it.

Left:
- Line coverage (gcov) as with Meson.
- Multi-config generators (Ninja Multi-Config, Visual Studio): the first configuration is used.
- Build and test presets; FetchContent dependencies, as the Wraps tab does for Meson.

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
- Manager window, left from its review (2026-12-23): the `@` completion takes half of the chat's height; the add popup
  reads the project's `agents.json` on the logic thread (a dead network disk would hold the window); the chat is written
  there too. In PRISM: code and tables of a list item are not indented, and list items have no space between them.
- Notifications (user, 2026-12-23): a desktop notification when something long ends while Candide is not the window in front: an agent's
  turn, a question that waits for the user, a build, a test run, a CI run. Clicking it shows the place. Off per kind in the settings;
  nothing for what ends in a few seconds. PRISM has no desktop notification yet: needs one per system (SDL has none).
- CPU and memory monitor (user, 2026-12-23): what this project's programs use, the runs, builds, tests, debugged program, agents and
  language servers with their children, as curves over time and a list by program, with "Stop". Tools for agents (`monitor.*`: what uses
  the most, the curve of a run, its peak), so one can look for a leak or see that a build needs fewer jobs. A notification when one uses
  too much for a while, or the machine is nearly out of memory; limits in the settings. PRISM's `examples/model_system_monitor` has the
  `/proc` part for Linux; macOS and Windows need theirs (psutil does all three). To design first.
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
  Left from its review of 2026-12-23: quoted text in a conversation is grey italics, upright would read better (PRISM's quote style); text
  typed and not sent is lost with the window, not with the tab; an answer given only in the chat is lost while no window is open.
  There already: the PR's files and comments (`ui/review_window.py`), Keep/Drop with removed lines shown in the editor, agent sessions.
  PRISM lacks: a widget inside a text view between two lines (a thread one can type in), and a side by side view that scrolls together.
- Git timeline (user, 2026-12-23): the project's commits as a graph, branches and merges as lanes, with who, when, tags, and where each
  branch and its upstream are; a click shows the commit's files and diff, right-click: check out, new branch, compare, "ask the agent". The
  same for one file or one selection (how it became what it is), and a bar over time to jump to a date. Candide has only the incoming and
  outgoing commits today. It must open at once on a repository of 100,000 commits: read by pages. PRISM needs a list whose rows draw lanes.
  To design first, with the user: a panel at the side, or a tab.
- Unread marks (user, 2026-12-23): a small dot on a tool panel's icon, folded or behind another tab, when it holds news: agent messages not
  read or a question, new commits, pull requests or issues on GitHub, failed tests, new problems. Showing the panel clears it. PRISM needs a
  badge on dock panels and side bar icons; GitHub needs a quiet periodic check.

## Diagrams of algorithms

From an agent that documented a cache's algorithm with `diagram.show` (added by the user, 2026-12-23):
`docs/feedback/2026-12-23-diagrams-of-algorithms.md`. Its 29-box diagram, in the appendix, is the test case.
Keep the anchors checked against the code: that is what it liked. In order:

1. Decisions and data stores look like themselves: every Mermaid shape is drawn as the same card today. PRISM's
   `Diagram` needs shapes.
2. An arrow the checker cannot see (a call through a template parameter) is told apart from one the code
   contradicts: confirmed, contradicted, unknown. An agent should never have to dot a real call.
3. A box without `click` whose label is a plain word ("miss", "COMMIT") is not "broken": looked up only when a symbol
   has exactly that name, left without an anchor otherwise.
4. Layout: a direction per subgraph, a way to keep boxes on one rank, edge labels always horizontal.
5. Long labels: the file and line under a box take less room (its tooltip, say), and the check says which labels are
   too long.

Export a diagram to SVG straight from its view (asked by the user, 2026-12-23): in the diagram's right-click menu,
for the agents' diagrams, the symbol graph and the module map. Whole diagram, not only what is in view.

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

## Projects in the background: left by the review of 2026-12-23

- Stop from the start window gives up after 2 s while a busy project may take 5: it says "Cannot stop", then the
  project stops. "Busy" and "asks you in its window" are told apart nowhere.
- `candide FOLDER` while the folder's background project is still starting says it is open in another window.
- The door takes a full CPU if the system refuses it new connections (no file descriptors left).
- macOS: a folder written in two cases (`Prog`, `prog`) is probably two folders for the lock.
- Windows: replacing a project's entry file while a start window reads it may fail; a short retry would do.
