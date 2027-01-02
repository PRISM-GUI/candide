# Backlog

New features and ideas. What is built but unfinished or wrong is in `unfinished.md`, and is fixed first.

Ideas the user asked to keep, not yet designed. Each needs a short design before it is built.

## Candide used as real people would

Asked by the user, 2026-12-26: use Candide as each of these people would, look for what is missing (not the common features, but those
that make sense to that person) and for what the UI and UX can do better. Make Candide a cozy place for a developer.

- [x] An Arduino beginner: the board asked for, libraries and compilers in one click, curves, serial port on Windows, fewer panels
- [x] An FPGA beginner: a folder of Verilog or VHDL files needs no project file, mistakes shown as a file is saved, a first test bench and
      the board's pins written for them
- [x] An FPGA expert: language servers and formatting for Verilog and VHDL, assertions proved, test benches in Python with cocotb
- [x] A C++ expert: errors in templates on the project's own line, memory errors, leaks and data races looked for, clang-tidy, macros replaced and the
      optimizer's reasons beside the code
- [x] A C expert: projects with only a Makefile or a `configure`, stopping when a value changes, memory, crashes, `man` pages. How a structure is laid out,
      stepping by instruction
- [x] An embedded expert: crash addresses with their lines, why an ARM chip faulted, FreeRTOS tasks, what the linker says at the project's line, STM32CubeMX
      projects, a board by its chip, what fills the flash and the RAM, how deep the stack goes. Stepping by instruction.
      The chip's register file (SVD) is offered and fetched. Left: logs through the probe (RTT, SWO)
- [x] A C++ developer who knows PRISM well: the window of the program beside its code, drawn again after each save, also for an agent. A click on a widget of
      the picture goes to its code. A tree of its widgets stands beside it (2026-12-27).
- [x] A hard-core software optimizer: the time of each line beside the code, what the processor counted (instructions a cycle, branches, caches), the change since the profile before.
      The cycles of each loop in the Assembly tab.
      A program and its benchmarks timed, and compared between two commits.
      Threads that wait for each other: said when the program is paused. How long the threads wait while it runs (2026-12-27).
- [x] Hide what has nothing to do with the project: no plot of compiled or embedded programs in Trends for a project in pure Python
- [x] Review every widget and panel. The Console is the project's own Python (the one that scripts Candide is apart, and hidden until asked for); Output and
      Debug Console wait until they have something to say; the panels of a side share their height; each empty one says what it is for. Kept
      apart: Run and Build (one is read while the other fills), Agents and Herdr

## Better CMake and Meson panels

Asked by the user, 2026-12-26: they could be far more ergonomic, readable and useful, and most of what these build systems can do should
be reachable from them.

Done the same day: the form that sets a folder up knows the project's options, machine files and presets; targets by kind with their
sources, run, debug and go to definition; several options at once, told from their defaults; libraries found; clean, install,
package, delete a folder. Left:

- [x] Tests: one suite or label, repeated until one fails, without the time limit, under valgrind
- [x] What a target depends on, and what depends on it
- [x] Two build folders compared: which options differ
- [x] Meson: `devenv` in a terminal, `format` for `meson.build`; CMake: package and workflow presets, components when installing

## The module map says how one module uses another

Asked by the user, 2026-12-26: a click, or a right click, on the link between two modules says how and where the first uses the second.
Done the same day (`core/module_uses.py`), for the numbers of the matrix too.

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

Since 2026-12-25 also: git churn and authors, per file and for some lines, the hot spots, the length of functions, and their
size in the built programs.
- Git churn and authors per line range (per file, and the hot spots, are done since 2026-12-25; who wrote the caret's line too).

More plots:
- Done 2026-12-25: profiles of Python files, of C and C++ targets and of a file's compiling as flame graphs, what `prism-trace` writes
  among them; names on the bars; the steps of the last build on a timeline.

## Agent sessions

Done 2026-12-16: Claude Code and opencode side by side in the Agents panel, with Candide's tools
over MCP, a preamble, folder or worktree sessions, merge/discard and auto mode. Since 2026-12-22 a
past session can be continued: `.candide/agents.kept` finds it, the agent replays it (`session/load`).

Left:
- Done 2026-12-23: a session can start *workers*, here or in another trusted project (`agents.*`,
  `docs/superpowers/specs/2026-12-23-manager-agent-design.md`); the "+" popup has a Project choice too.
  A worker of another project is reviewed from this window too, and a worker can work on another machine, since 2026-12-25.

- **Cloud agents through Claude Code on the web** (subscription, not API; asked 2026-12-31). For a computer too small for
  the work: the agent runs in Anthropic's cloud on the user's Claude plan (Pro, Max, Ultra, Team or Enterprise seats; it counts
  toward the plan's limits, with no API billing). Source: https://code.claude.com/docs/en/claude-code-on-the-web
  - Start: `claude --cloud "<task>"` clones the folder's GitHub remote at the current branch (push first). A local
    repository without GitHub can be bundled when under 100 MB, its untracked files left out.
  - Follow-ups: `claude -p "<msg>" --cloud <session-id> --output-format json` answers `{ok, session_id, url}`.
  - Bring it back: `claude --teleport <session-id>` (a clean checkout of the same repository, the branch pushed, the same
    claude.ai account), or fetch the branch the session pushed; then Candide's usual review.
  - Limit: no stream of events (`stream-json` is not taken with `--cloud`, and there is no SDK), so the UI shows only how
    it is, a link to claude.ai/code and "Bring it back": no live chat, no timeline.
  - UI: a "Run in the cloud" choice when an agent or a sub-agent starts, shown in the tree and the tabs with its link.
  - Tests with a fake `claude`, never the user's plan.

## GitHub

Done 2026-12-22: clone from the start window, the GitHub panel with issue and pull request tabs, an issue to
an agent to a pull request (`docs/superpowers/specs/2026-12-22-github-design.md`).

Pull request review, failed CI runs, `#123` in the agent prompt and releases: done the same day.

## Settings and key bindings

Done 2026-12-22: `settings.toml` (theme, format on save, keys), the Settings window, presets for VS
Code and JetBrains, keys in the command palette.

Left:
- More settings as features need them. (The font of code, The language servers and the formatters: done 2026-12-25. Zoom, indentation, the monitor's limits: done 2026-12-24.)
- Editing code, done 2026-12-24: indentation from `.editorconfig` or the file, lines moved, duplicated, put in comments.
  Brackets and quotes closed as they are typed: the same day (a setting turns it off).
  Several carets (Ctrl+D, Ctrl+Shift+L, Alt+click, Ctrl+Alt+Up and Down): 2026-12-25.

## Everyday editing

What people reach for without thinking and Candide lacked on 2026-12-25 (looked for in the code). Being done:

- What a call takes, shown while it is typed, and the other uses of the name under the caret, lit: done 2026-12-25.
- Long lines wrapped: done the same day (View menu, Alt+Z).

- [x] A preview of reStructuredText (`.rst`) beside its text, as Markdown has: Sphinx's directives and roles too, links between the pages. Asked for on
      2026-12-27; Speasy's documentation (`speasy/docs`, 142 files) to try it on.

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

Done 2026-12-25: an ACP agent over ssh, with questions, diffs and the Keep/Drop review
(`docs/superpowers/specs/2026-12-25-agents-over-ssh-design.md`). Left: Candide's own tools for it (they would answer for this machine), and
another project than the one open here.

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

## Drawing diagrams by hand (added by the user, 2027-01-02)

"A diagram drawing tool that users can use in candide to document anything". Today a diagram is written as Mermaid or made by an agent,
never drawn with the mouse.

- [ ] A tab where one draws: shapes, text, arrows that stay tied to their shapes when these move, groups, colours; alignment, undo, copy and
      paste. For anything: an architecture, a protocol, an instrument, a wiring, an idea.
- [ ] The drawing is a text file of the project, so that git shows its changes, and it shows in the Markdown preview. Export as SVG and PNG.
- [ ] Agents read it and change it, as they do with `diagram.show`.

Decided by the user (2027-01-02): the file is Excalidraw's (`.excalidraw`, JSON), which others can open; other formats later, such as
draw.io's. What Candide does not know in a file is kept when it is saved. To settle first: whether a Mermaid diagram can be opened and
arranged by hand. To start from: PRISM's diagram widget and its node board, which already have boxes, wires, zoom and selection.
The canvas itself belongs in PRISM, the file and the tab in Candide.

## Reviewing the interface of a library

From an agent (Mistral Vibe) that reviewed a C++ plotting library in Candide, 2027-01-01. It had not found Candide's tools, which were hidden from it:
done, it is told now how to reach them. What it asked for besides, and Candide has not:

- **What changed in the interface since a release**: done 2027-01-01 (Git > Interface Since a Release…, `code.interface_changes`).
- **A scratch file compiled as the project's**: a file outside the build, with the include paths and flags of a target, completions, its errors in the
  editor, and Run. Agents write the compiler's command by hand today to try ten lines.
- **Snippets in the documentation that know the code**: in a Markdown page, a name in a block of code opens its definition, and its signature shows
  under the pointer.
- Public functions without documentation, as facts.

Comparing the setters of a class with the fields of an options struct is one project's rule: an agent does it with `graph.members`.

## A big review of PRISM and Candide (later)

Asked by the user, 2026-12-25.

- What Candide has that any application would want moves into PRISM: go through `src/candide/ui` file by file, and say for each why it stays or goes.
- PRISM does not turn into a mess: widgets are sorted in families that are the same in the headers, the Python module, the gallery and the
  manual; one is found by what it does; no two do the same thing under different names.
- What a program does not use costs it nothing: building time (heavy headers, one header that brings all), size of the program, start-up time,
  libraries. Measure first: a window with one button, by what it includes and links. The size on a small chip counts too.
- PRISM's own build is getting long (over an hour on GitHub's Windows and Mac machines): find what takes the time.

Looked at on 2026-12-25. To do, the first ones first:

- **To PRISM, from Candide.** Done: names for the icons of its font, fields made while a window runs, what an empty list says; a file that includes the main
  header compiles in 13 s instead of 27. The popup to choose something by typing is PRISM's
  `Chooser`; Candide keeps its own, which has more (right clicks, rows that arrive later).
  Later, if another application asks: the diff with its notes above the lines (`ui/review_view.py`), the line that offers one thing (`ui/offers.py`).
- **What a program pays for.** Done: an app builds PRISM's optional parts only when it links them, and never its Python module; the manual says what each
  brings. ycpp is compiled for an app that links it only (2026-12-27); a few small C libraries still are for all, some fifteen seconds.
- **Stays here.** The rest of `src/candide/ui` is about projects, tools and agents: read file by file for its first lines and what it imports.

## Build systems

Asked by the user, 2026-12-25: better integration, for example an easy limit on how many files compile at the same time, for small machines.

- The limit is done, 2026-12-25: Settings > "Files compiled at once", for Meson, CMake, Cargo, Go and Arduino, a number or
  what the free memory allows. The two slowest files are said at the end of a long build. A limit for a single project: done 2026-12-27. How far a build is (37 of 120) is in the status bar since 2026-12-25.

## Adding a project to the window of several projects (asked by the user, 2027-01-02)

- [ ] "+" there offers what the start window does, in the same way: New Project… from a template, Open Folder…, Clone from GitHub… (one's own
  repositories, or any address), and the projects opened before. What is made or cloned joins the list, instead of opening a window of its own.
  Today "+" lists known projects and takes another folder, no more: nothing can be cloned or created from there.
  The choice of the project's agent, which only "+" has, stays.
- Not "Several Projects…": one is in that window already.
- One part for both windows (`ui/start_window.py` has it all in its own class, `ui/manager_window.py` its own small form), so that what is added to one
  is in the other too. What differs is only what happens with the folder once it is there. To do after the branch `tidy`, which moves these files.

## Groups of projects, each with its manager (agreed with the user, 2027-01-02)

For families of projects worked on together: SciQLop, SciQLopPlots, NeoQCP and speasy; PRISM and Candide. In the window of several projects, after its "+"
(the section above). In this order:

- [ ] Groups in the list: named by the user, shown as sections that fold; a folded one still says that one of its agents works or waits. A project may be in
  two. `@group` writes to all its projects. Kept in `manager/projects.json`, whose lists of today stay readable: a project without a group is as now.
- [ ] One manager per group: a conversation of its own, its agent, model and effort too, that sees and can start the projects of its group only. The
  general manager stays, for all of them. No manager talks to another: each level would cost tokens and lose details.
- [ ] Later, proposed and not decided: who uses whom inside a group, read from the build files (Meson's wraps, `pyproject.toml`) and corrected by the
  user, so that a change in PRISM is built and tested with Candide before a release, and both changes are reviewed together.

## What each kind of developer misses (a review the user brought, 2027-01-02; to discuss, nothing decided)

`docs/feedback/2027-01-02-gaps-by-developer.md`, whole and as it came: what is missing for beginners, C++/Qt, embedded, FPGA, Python and data science. The user
does not agree with all of it: nothing in it is to be started before that talk. Looked at against the code the same day: most of what it calls missing is
missing (Conan, vcpkg, `.ui` files, nox and tox, RTT and SWO, experiment tracking, interactive plots). Not right: py-spy, whose recordings open as profiles.

## PRISM for a newcomer (a review the user brought, 2027-01-02)

- [ ] `doc/history/review-2027-01-02-onboarding.md` in PRISM, whole. What was checked of it the same day is true. Its own order, which is a good one:
  "Your first app" grows one app through its five steps, `view()` before "Build it"; the packages a bare Linux needs, and `pip` among the ways in, up to
  running an example; a changelog and how to upgrade; what to do when something goes wrong, and what works on which system; the reference says what it covers.

## Windows on ARM (asked by the user, 2027-01-02: later)

- [ ] prism-gui's wheel for Windows on ARM (`win_arm64`), then Candide's installer for it. Until then such a computer runs the x86 ones, translated.

What is known: GitHub's `windows-11-arm` machines are free for public repositories, so the wheel can be built and tested on a real one. In PRISM it
is a line in `.github/workflows/wheels.yml`, `*-win_arm64` off the skip list of `pyproject.toml`, and the terminal's engine: our build takes Ghostty's
x86 DLL by its name (`subprojects/ghostty-vt-windows.wrap`); Ghostty publishes the ARM one beside it (`aarch64-windows-gnu`). Candide's compiled
dependencies looked at have such wheels already: DuckDB, NumPy, pandas, resvg-py, pypdfium2, psutil, pydantic, regex, ninja, Node. Visual Studio's ARM compiler was never tried on PRISM.

## FPGA and microcontrollers

Idea of 2026-12-23 (user). All of it as plugins, each with a good first-run experience and project templates.

- FPGA: LiteX and Amaranth projects; the tools from YosysHQ's
  [oss-cad-suite-build](https://github.com/YosysHQ/oss-cad-suite-build); simulation; flashing a board; and so on.
- First run: the plugin finds what is missing (toolchain, board support) and offers to install it, then a template
  gives a project that builds and flashes at once.

Answered by the user, 2026-12-25: they have a Tang Nano 20K, a ULX3S and an Olimex GateMateA1-EVB, and write VHDL, LiteX and Amaranth;
Verilog too should work. One copy of the tools for all projects. Then the most common FPGA boards that open source tools support. For
microcontrollers, some ESP32 and STM32: those PRISM supports, and other common ones.

Asked the same day: "being able to quickly setup a small project with a simple module and simulating and seeing the waves in Candide
would be awesome". It needs no board, so it is the first step.
And: "diagram view of the code for FPGA would make a lot of sense": the modules as boxes with the wires between them, the second step.

Draft of the design, with the boards and the steps: `docs/superpowers/specs/2026-12-25-boards-design.md`.
Built 2026-12-25: step 1, VHDL and Verilog (`plugins/fpga.py`, `core/vcd.py`, `ui/waves_tab.py`), and step 2, the block diagram
(`plugins/hdl_design.py`, `plugins/hdl_blocks.py`, `ui/blocks_tab.py`). Steps 3 and 4 are built too (`boards/`, `plugins/fpga_boards.py`, the "FPGA board"
template), their three bitstreams made with the real tools: whether the LEDs blink is for the user to say. Left of step 1:
a test bench in Verilog for a module in VHDL, or the other way.
Step 5 is built (`hdl_helper/`, `plugins/hdl_python.py`, Amaranth and LiteX in the two templates), and step 6, the Board panel (`core/board.py`, `core/serial_port.py`, `ui/board_window.py`).
Step 7 is built (`boards/mcu/`, `plugins/mcu.py`, `plugins/esp_idf.py`, the "Microcontroller board" template): nineteen STM32, ESP32, Raspberry Pi Pico and Arduino (`plugins/arduino.py`) boards, all compiled
with the real tools; whether the LEDs blink is for the user to say. "Debug on the Board" (`plugins/mcu_debug.py`) is built too, tried on an emulator.

Asked by the user, 2026-12-25, in the evening of the first version:

- **Better waves**, closer to GTKWave or ModelSim: groups and dividers, colours, several radixes and enumerations by name, analogue traces,
  two cursors with the time between them, a search for the next edge or value, signals dragged from the code or the design's tree, the
  arrangement kept with the project.
  Built (`ui/waves_tab.py` on PRISM's plot, needs prism-gui 0.1.18), with the states of a Verilog machine by name. The names of
  a package or an included file are found too; the code's right-click menu sends a signal to the waves.
- **Better diagrams** of a design: a module's inside as a schematic (registers, multiplexers, operators), state machines, a bus as one wire,
  going into a module and back in place.
  Built (`plugins/hdl_schematic.py`, `plugins/hdl_states.py`).
- **Better LiteX support**: to look at first, whether LiteX has tooling for diagrams of a SoC and for links from them to the code (its
  exported `csr.json` and memory map, Migen's names and source lines); the SoC as a diagram (processor, bus, peripherals, their addresses),
  each box a link to its Python class.
  Built: "System" in View > Block Diagram (`core/soc.py`, `ui/soc_drawing.py`).
- **The chip after place and route**, linked to the code and to the diagrams, as the Assembly tab links a function to its instructions:
  the die with what each cell and wire comes from, a click on a line of code lights its cells, a click on a cell opens its line; use and
  timing by module, the critical path drawn on the chip.
  Built the same day: View > Chip (docs/manual/boards.md). The slowest path follows its wires too. So do those a chosen cell drives, and a list says how much of the chip is taken. A path of each clock is offered. A build is compared with the one before.

Looked into the same day. nextpnr writes all of it without its window, for every family: `--write` a JSON with the place of each cell
(`NEXTPNR_BEL`: `X3Y43/LUT0`, a tile and a slot in it) and the route of each net (`ROUTING`), `--report` the use and the critical paths,
`--placed-svg` and `--routed-svg` its own drawing. Most cells keep `src`, the lines they come from, the user's after those of Yosys's
library (`...cells_map.v:31.7|src/my_tool.vhd:22.5`), as the Assembly tab's debug information. So: the chip as a grid of tiles from the
places themselves, coloured by module, first; the exact shapes of its window (`gui/fpgaviewwidget.cc`) are in the program only. LiteX has
no diagram tool: its `csr.json` names the memory map, the registers and each peripheral with its class, which a diagram can be made from.

## Finding where the memory goes (suggested by the SciQLop session, 2026-12-26; to agree with Alexis)

From a real case, a leak of 470 MB at each open and close of a catalogue in SciQLop/cocat-rs, and 14 GB for six open ones:
`SciQLop/docs/2026-12-26-catalogue-memory-and-startup-freeze.md`. The Monitor panel tells the memory of a program, not which code
holds it. Most useful first:

- [ ] Repeat and compare: a snippet or a test run N times in one process, the memory left after each round, and whether it grows.
      Also a command for agents. The first to build.
- [ ] A memory profile in the flame graph tab: bytes still held by call stack, Python and native (memray, heaptrack), and on the lines.
- [ ] Cost per item: run with N, 2N, 4N; bytes and time per item.
- [ ] A memory limit on what an agent starts, with a clear answer when it is reached.
- [ ] Freezes of a window with their cause: the longest pause of the main thread, its stack, who held the GIL.
- [ ] Memory per test in Trends, with a budget.
- [ ] Who owns what: the fields that keep a type alive, beside `mem::forget`, `Box::leak`, `release()`.
- [ ] From a Python call to the native function in another project whose sources are on this computer.
- [ ] In a review: comments that state a cost nobody measured.

## Building and running on another machine (2026-12-27; to agree with Alexis)

- [ ] The files here, the compiler, the tests, the debugger and the language servers on a stronger machine: a Coder workspace or any computer reached by
      ssh. Alexis builds PRISM there by hand today, to save the memory of the laptop. To settle first: a copy kept up to date (as Candide's own
      remote agents have it), or a Candide server there with the window here, as VS Code does.
