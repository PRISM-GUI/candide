# Backlog

New features and ideas. What is built but unfinished or wrong is in `unfinished.md`, and is fixed first.

Ideas the user asked to keep, not yet designed. Each needs a short design before it is built.

## Offering help at the right moment

Asked by the user, 2026-12-24: Candide should see what is missing or went wrong, and offer the next step, instead of waiting to be asked.

- A Python project without an environment: done, 2026-12-24. The line above the files (`ui/offers.py`) is there for the others.
- A build, a test run or a program fails: "Ask an agent" in the panel that shows it, done 2026-12-24, with the files changed since
  the same command last worked. One failed test is asked about from its row, a file's problems from the Problems panel.
- Missing tools: "Set Up Tools…" (File menu, Start tab) lists what the project and Candide use, with one click for each; what a project
  needs is offered above the files. Done 2026-12-24, with the Python debugger, a button in the GitHub panel and `project.tools` for agents.
  Plugins add their own to
  `core.tool_checks`. Whether each agent is logged in: done 2026-12-25. Left: a model chosen.
- A first start: done 2026-12-24 (`ui/first_steps.py`): theme and keys in the start window, one line in a project opened first.
- A project just opened: "This project" on the Start tab, done 2026-12-24 (`ui/project_summary.py`): build system, Python, tests, GitHub,
  what is not installed, and what is left to do.

How it should behave: one line where the thing happened, not a window over the work; never twice for the same thing once refused ("Not
for this project", "Never"); nothing is installed or sent without a click, and the exact command is shown first; nothing runs in a folder
that is not trusted. One place for all of it: a list of checks (what is needed, how to see it, how to fix it) that plugins can add to.

## Facts over time

Done 2026-12-22: each Meson build and test run is kept with its date and commit
(`core/facts_history.py`), and `facts.snapshot` keeps the current facts. The Trends tab charts them
(`charts.toml`, the user's own beside `settings.toml`): warnings, build and test times, compile time
per file, tests that got slower or fail now and then.

More facts, each one only a producer and a chart:
- Git churn and authors per line range (per file, and the hot spots, are done since 2026-12-25).
- Size of a function in the binary (from a map file); its length in lines, from the language server, is done since 2026-12-25.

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
- A worktree's language server (about 260 MB for Python) starts at the agent's first question on the code, then stays until the session ends: stop it when idle.
- Done 2026-12-23: a session can start *workers*, here or in another trusted project (`agents.*`,
  `docs/superpowers/specs/2026-12-23-manager-agent-design.md`); the "+" popup has a Project choice too.
  A worker of another project is reviewed from this window too since 2026-12-25. Left: workers on other machines.

## GitHub

Done 2026-12-22: clone from the start window, the GitHub panel with issue and pull request tabs, an issue to
an agent to a pull request (`docs/superpowers/specs/2026-12-22-github-design.md`).

Pull request review, failed CI runs, `#123` in the agent prompt and releases: done the same day.

## Settings and key bindings

Done 2026-12-22: `settings.toml` (theme, format on save, keys), the Settings window, presets for VS
Code and JetBrains, keys in the command palette.

Left:
- Keys that only apply in one place: needs PRISM. (Two keys in a row, Ctrl+K Ctrl+S: done 2026-12-22.)
- More settings as features need them. (The font of code, The language servers and the formatters: done 2026-12-25. Zoom, indentation, the monitor's limits: done 2026-12-24.)
- Editing code, done 2026-12-24: indentation from `.editorconfig` or the file, lines moved, duplicated, put in comments.
  Brackets and quotes closed as they are typed: the same day (a setting turns it off).
  Several carets (Ctrl+D, Ctrl+Shift+L, Alt+click, Ctrl+Alt+Up and Down): 2026-12-25.

## Everyday editing

What people reach for without thinking and Candide lacked on 2026-12-25 (looked for in the code). Being done:

- Go to a line (Ctrl+G, and `name:42` in Go to File); new file and folder, delete, save all from the menus and the Files panel.
- What a call takes, shown while it is typed (signature help). The other uses of the name under the caret, lit.
- The selection grown to what is round it, and back. Imports put in order.
- What a file was before, by date, also between two commits and after an agent wrote it (a local history).
- Long lines wrapped: done the same day (View menu, Alt+Z).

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

Done 2026-12-25: a failure, an issue, a pull request, problems or the selected lines given to an agent that already runs, in the
Agents panel or in a Herdr terminal (`ui/task_takers.py`).

Left: a real ACP agent over ssh, which would bring questions, diffs and the Keep/Drop review to other machines.

Keep in mind: core is a preview (0.x, "the API only grows"); a status is only known for programs that
report it (OSC 7501); its trust model (`docs/security.md`), since a client can type in any terminal. Herdr
0.9's socket is another protocol: do not build on it.
- A manager window above several projects: `docs/superpowers/specs/2026-12-23-manager-window-design.md` (approved 2026-12-23). Done 2026-12-23. Its model, its effort and one of its past conversations can be chosen since 2026-12-25. Left: a run with a real agent, on macOS and on Windows.
- CPU and memory monitor (user, 2026-12-23), done the same day: the Monitor panel (each program with its children, curves, peaks, Stop),
  `monitor.programs` and `monitor.history` for agents, a notification for too much memory or a core kept busy. Since 2026-12-25 the
  peaks are kept over days (Trends) and disk use is shown. No network: no system tells it for each program without the administrator's rights.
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
  out, new branch, ask an agent, one file's history). Since 2026-12-24 the history of a
  selection and two commits compared, since 2026-12-25 a bar over time to jump to a date.

## Text that answers the pointer (done 2026-12-25)

Asked by the user, 2026-12-25: "make MD preview more interactive, we should be able to select and copy text and click links/urls, also in
code we should be able to open URLs maybe with CTRL+click".

- Markdown preview: select text and copy it; a click opens a web address in the browser, a link to a file of the project in a tab, a link to
  a heading (`#install`) goes there.
- Code: Ctrl+click (Cmd on a Mac) opens the web address under the pointer; it is underlined while the key is held.

## Diagrams of algorithms

From an agent that documented a cache's algorithm with `diagram.show` (added by the user, 2026-12-23):
`docs/feedback/2026-12-23-diagrams-of-algorithms.md`. Its 29-box diagram, in the appendix, is the test case.
All done: shapes, calls the checker cannot see, plain words, long labels, and the layout (a direction for each
subgraph, longer arrows and `~~~` for the ranks).

## Assembly beside the code

Asked by the user, 2026-12-25: "a compiler explorer mode, and also being able to select a C or C++ block/function and right-click->show
assembly would be nice". The first design of Candide had it too (`superpowers/specs/2026-11-30-candide-architecture-design.md`).

Two things, on one base: compile one file with the project's own command (from its compile commands) to assembly with line information,
names made readable, and know which instruction comes from which line.

- Show Assembly, first: in the right-click menu of a C or C++ editor, for the selected lines or the function under the pointer. The
  assembly opens in a tab beside the code; a line chosen on one side lights up the other. It says the compiler and the flags.
- The explorer: the same, kept up to date while typing (from a copy of the text, never the build folder), with other flags or
  another compiler side by side, and what changed between the two marked.
- To think about: a template or an inline function has no assembly of its own, only where it is used, and that is to be said; a debug
  build shows code nobody runs, so the optimisation level is chosen there; with link-time optimisation the object file has no final code.
- A file is compiled only in a trusted folder. For agents, a read-only command gives the assembly of a function.

## FPGA and microcontrollers

Idea of 2026-12-23 (user). All of it as plugins, each with a good first-run experience and project templates.

- FPGA: LiteX and Amaranth projects; the tools from YosysHQ's
  [oss-cad-suite-build](https://github.com/YosysHQ/oss-cad-suite-build); simulation; flashing a board; and so on.
- Microcontrollers: Arduino, ESP32 and others.
- First run: the plugin finds what is missing (toolchain, board support) and offers to install it, then a template
  gives a project that builds and flashes at once.

Answered by the user, 2026-12-25: they have a Tang Nano 20K, a ULX3S and an Olimex GateMateA1-EVB, and write VHDL, LiteX and Amaranth;
Verilog too should work. One copy of the tools for all projects. Then the most common FPGA boards that open source tools support. For
microcontrollers, some ESP32 and STM32: those PRISM supports, and other common ones.

Asked the same day: "being able to quickly setup a small project with a simple module and simulating and seeing the waves in Candide
would be awesome". It needs no board, so it is the first step.
And: "diagram view of the code for FPGA would make a lot of sense": the modules as boxes with the wires between them, the second step.

Draft of the design, with the boards and the steps: `docs/superpowers/specs/2026-12-25-boards-design.md`.
Nothing built.
